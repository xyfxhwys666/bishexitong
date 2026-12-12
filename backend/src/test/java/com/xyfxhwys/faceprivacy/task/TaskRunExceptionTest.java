package com.xyfxhwys.faceprivacy.task;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.HttpServerErrorException;
import org.springframework.web.client.ResourceAccessException;
import static org.junit.jupiter.api.Assertions.*;

class TaskRunExceptionTest {
    @Test
    void invalidImageMustNotRetryButTemporaryFailuresCan() {
        assertFalse(new TaskRunException("invalid", new HttpClientErrorException(HttpStatus.UNPROCESSABLE_ENTITY)).isRetryable());
        assertTrue(new TaskRunException("busy", new HttpClientErrorException(HttpStatus.TOO_MANY_REQUESTS)).isRetryable());
        assertTrue(new TaskRunException("service", new HttpServerErrorException(HttpStatus.SERVICE_UNAVAILABLE)).isRetryable());
        assertTrue(new TaskRunException("network", new ResourceAccessException("timeout")).isRetryable());
        assertFalse(new TaskRunException("parse", new IllegalArgumentException()).isRetryable());
    }
}
