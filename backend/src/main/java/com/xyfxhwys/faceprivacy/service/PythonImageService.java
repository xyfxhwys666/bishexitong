package com.xyfxhwys.faceprivacy.service;

import java.io.IOException;

import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.MediaType;
import org.springframework.http.HttpStatusCode;
import org.springframework.stereotype.Service;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.util.MultiValueMap;
import org.springframework.web.client.RestClient;
import org.springframework.web.multipart.MultipartFile;

@Service
public class PythonImageService {

    private final RestClient restClient;

    public PythonImageService(RestClient pythonRestClient) {
        this.restClient = pythonRestClient;
    }

    public String process(MultipartFile file, String strategy, String privacyLevel) {
        try {
            return process(file.getBytes(), file.getOriginalFilename(), strategy, privacyLevel, 0, "");
        } catch (IOException ex) {
            throw new IllegalStateException("failed to read uploaded file", ex);
        }
    }

    public String process(byte[] bytes, String filename, String strategy, String privacyLevel) {
        return process(bytes, filename, strategy, privacyLevel, 0, "");
    }

    public String process(byte[] bytes, String filename, String strategy, String privacyLevel, long taskId, String progressToken) {
        var resource = new ByteArrayResource(bytes) {
            @Override
            public String getFilename() {
                return filename == null || filename.isBlank() ? "upload.jpg" : filename;
            }
        };
        MultiValueMap<String, Object> body = new LinkedMultiValueMap<>();
        body.add("file", resource);
        body.add("strategy", strategy);
        body.add("privacy_level", privacyLevel);
        body.add("task_id", String.valueOf(taskId));
        body.add("progress_token", progressToken);
        byte[] responseBytes = restClient.post()
                .uri("/api/v1/process")
                .contentType(MediaType.MULTIPART_FORM_DATA)
                .accept(MediaType.APPLICATION_JSON)
                .body(body)
                .retrieve()
                .onStatus(HttpStatusCode::isError, (request, response) -> {
                    byte[] errorBody = response.getBody().readAllBytes();
                    String message = new String(errorBody, java.nio.charset.StandardCharsets.UTF_8);
                    throw new IllegalStateException("Python图像服务返回HTTP " + response.getStatusCode().value()
                            + (message.isBlank() ? "" : ": " + message.substring(0, Math.min(300, message.length()))));
                })
                .body(byte[].class);
        return responseBytes == null ? "" : new String(responseBytes, java.nio.charset.StandardCharsets.UTF_8);
    }
}
