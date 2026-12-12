package com.xyfxhwys.faceprivacy.task;

public class TaskRunException extends RuntimeException {
    public TaskRunException(String message, Throwable cause) {
        super(message, cause);
    }

    public boolean isRetryable() {
        Throwable cause = getCause();
        if (cause instanceof org.springframework.web.client.RestClientResponseException response) {
            int code = response.getStatusCode().value();
            return code == 429 || code >= 500;
        }
        return cause instanceof org.springframework.web.client.ResourceAccessException;
    }
}
