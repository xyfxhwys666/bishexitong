package com.xyfxhwys.faceprivacy.task;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.xyfxhwys.faceprivacy.auth.AuthSessionService;
import com.xyfxhwys.faceprivacy.auth.ForbiddenException;
import com.xyfxhwys.faceprivacy.service.PythonImageService;
import java.io.IOException;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

@Service
public class TaskService {

    private final ProcessingTaskRepository repository;
    private final PythonImageService pythonImageService;
    private final ObjectMapper objectMapper;

    public TaskService(
            ProcessingTaskRepository repository,
            PythonImageService pythonImageService,
            ObjectMapper objectMapper
    ) {
        this.repository = repository;
        this.pythonImageService = pythonImageService;
        this.objectMapper = objectMapper;
    }

    public TaskView process(MultipartFile file, String strategy, String privacyLevel) {
        String filename = file.getOriginalFilename() == null ? "upload.jpg" : file.getOriginalFilename();
        ProcessingTask task = repository.save(new ProcessingTask(filename, strategy, privacyLevel, "normal"));
        try {
            task.markProcessing();
            execute(task, file.getBytes());
            return TaskView.from(repository.save(task));
        } catch (Exception ex) {
            String message = userMessage(ex);
            task.fail(message);
            repository.save(task);
            throw new TaskProcessingException(task.getId(), message, ex);
        }
    }

    public ProcessingTask createQueued(String filename, String strategy, String privacyLevel, String priority) {
        return repository.save(new ProcessingTask(filename, strategy, privacyLevel, priority));
    }

    public ProcessingTask createQueued(
            String filename,
            String strategy,
            String privacyLevel,
            String priority,
            String ownerUsername
    ) {
        return repository.save(new ProcessingTask(filename, strategy, privacyLevel, priority, ownerUsername));
    }

    public void execute(ProcessingTask task, byte[] rawImage) {
        try {
            JsonNode result = objectMapper.readTree(
                    pythonImageService.process(rawImage, task.getOriginalFilename(), task.getStrategy(), task.getPrivacyLevel(),
                            task.getId(), task.getProgressToken())
            );
            JsonNode metrics = result.path("metrics");
            String appliedStrategy = result.path("strategy").asText(task.getStrategy());
            String agentTrace = result.has("agentTrace")
                    ? objectMapper.writeValueAsString(result.path("agentTrace"))
                    : null;
            JsonNode privacyEvaluation = result.path("privacyEvaluation");
            Double faceRoiPsnr = metrics.hasNonNull("faceRoiPsnr") ? metrics.path("faceRoiPsnr").asDouble() : null;
            Double faceRoiSsim = metrics.hasNonNull("faceRoiSsim") ? metrics.path("faceRoiSsim").asDouble() : null;
            Double faceAreaRatio = metrics.hasNonNull("faceAreaRatio") ? metrics.path("faceAreaRatio").asDouble() : null;
            task.complete(
                    result.path("faceCount").asInt(),
                    metrics.path("psnr").asDouble(),
                    metrics.path("ssim").asDouble(),
                    metrics.path("elapsedMs").asDouble(),
                    faceRoiPsnr,
                    faceRoiSsim,
                    faceAreaRatio,
                    result.path("imageBase64").asText(),
                    appliedStrategy,
                    agentTrace,
                    privacyEvaluation.path("detectedFacesAfter").asInt(),
                    privacyEvaluation.path("detectionSuppressionRate").asDouble()
            );
            task.setProgressEvents(findEntity(task.getId()).getProgressEvents());
            repository.save(task);
        } catch (Exception ex) {
            throw new TaskRunException(userMessage(ex), ex);
        }
    }

    public synchronized void appendProgress(long id, String token, JsonNode event) {
        ProcessingTask task = findEntity(id);
        if (token == null || !java.security.MessageDigest.isEqual(
                task.getProgressToken().getBytes(java.nio.charset.StandardCharsets.UTF_8),
                token.getBytes(java.nio.charset.StandardCharsets.UTF_8))) {
            throw new com.xyfxhwys.faceprivacy.auth.UnauthorizedException("invalid progress token");
        }
        try {
            var existing = objectMapper.readTree(task.getProgressEvents());
            var updated = objectMapper.createArrayNode();
            existing.forEach(updated::add);
            String message = event.path("message").asText("任务步骤已更新");
            var safeEvent = objectMapper.createObjectNode();
            safeEvent.put("phase", event.path("phase").asText("working"));
            safeEvent.put("message", message.substring(0, Math.min(200, message.length())));
            safeEvent.put("time", java.time.Instant.now().toString());
            updated.add(safeEvent);
            task.setProgressEvents(objectMapper.writeValueAsString(updated));
            repository.save(task);
        } catch (IOException ex) {
            throw new IllegalStateException("failed to append task event", ex);
        }
    }

    public List<TaskSummary> recent() {
        return repository.findTop20ByOrderByCreatedAtDesc().stream().map(TaskSummary::from).toList();
    }

    public List<TaskSummary> recent(AuthSessionService.Session session) {
        return repository.findAll().stream()
                .filter(task -> canAccess(task, session))
                .sorted((left, right) -> right.getCreatedAt().compareTo(left.getCreatedAt()))
                .limit(20)
                .map(TaskSummary::from)
                .toList();
    }

    public TaskView find(long id) {
        return repository.findById(id)
                .map(TaskView::from)
                .orElseThrow(() -> new TaskNotFoundException(id));
    }

    public TaskView find(long id, AuthSessionService.Session session) {
        ProcessingTask task = findEntity(id);
        assertAccess(task, session);
        return TaskView.from(task);
    }

    public TaskStatistics statistics() {
        return statistics(repository.findAll());
    }

    public TaskStatistics statistics(AuthSessionService.Session session) {
        List<ProcessingTask> tasks = repository.findAll().stream()
                .filter(task -> canAccess(task, session))
                .toList();
        return statistics(tasks);
    }

    private TaskStatistics statistics(List<ProcessingTask> tasks) {
        long completed = tasks.stream().filter(task -> "COMPLETED".equals(task.getStatus())).count();
        long processing = tasks.stream()
                .filter(task -> "QUEUED".equals(task.getStatus()) || "PROCESSING".equals(task.getStatus()))
                .count();
        long failed = tasks.stream().filter(task -> "FAILED".equals(task.getStatus())).count();
        long agentTasks = tasks.stream().filter(task -> "auto".equals(task.getStrategy())).count();
        double averageSsim = average(tasks, true);
        double averagePsnr = average(tasks, false);
        Map<String, Long> strategyCounts = new LinkedHashMap<>();
        tasks.stream()
                .filter(task -> "COMPLETED".equals(task.getStatus()))
                .map(ProcessingTask::getAppliedStrategy)
                .forEach(strategy -> strategyCounts.merge(strategy, 1L, Long::sum));
        return new TaskStatistics(
                tasks.size(),
                completed,
                processing,
                failed,
                agentTasks,
                averageSsim,
                averagePsnr,
                strategyCounts
        );
    }

    private double average(List<ProcessingTask> tasks, boolean ssimMetric) {
        return tasks.stream()
                .filter(task -> "COMPLETED".equals(task.getStatus()))
                .map(task -> ssimMetric ? task.getSsim() : task.getPsnr())
                .filter(value -> value != null)
                .mapToDouble(Double::doubleValue)
                .average()
                .orElse(0.0);
    }

    public ProcessingTask findEntity(long id) {
        return repository.findById(id)
                .orElseThrow(() -> new TaskNotFoundException(id));
    }

    public ProcessingTask save(ProcessingTask task) {
        return repository.save(task);
    }

    public void recoverInterruptedTasks() {
        repository.findAll().stream()
                .filter(task -> "QUEUED".equals(task.getStatus()) || "PROCESSING".equals(task.getStatus()))
                .forEach(task -> {
                    task.fail("服务已重启，内存原图已清理，请重新上传图片");
                    repository.save(task);
                });
    }

    public void assertAccess(ProcessingTask task, AuthSessionService.Session session) {
        if (!canAccess(task, session)) {
            throw new ForbiddenException("无权访问该任务");
        }
    }

    private boolean canAccess(ProcessingTask task, AuthSessionService.Session session) {
        return session.isAdmin() || Objects.equals(task.getOwnerUsername(), session.username());
    }

    private String userMessage(Exception ex) {
        if (ex instanceof TaskProcessingException taskProcessingException) {
            return taskProcessingException.getMessage();
        }
        if (ex instanceof IOException) {
            return "无法解析图像处理服务返回的数据";
        }
        String message = ex.getMessage();
        return message == null || message.isBlank() ? "图像处理失败，请检查服务状态" : message;
    }
}
