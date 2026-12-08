package org.imperial.mrc.hint.integration

import com.fasterxml.jackson.databind.ObjectMapper
import org.assertj.core.api.Assertions.assertThat
import org.junit.jupiter.api.Test
import org.springframework.boot.test.web.client.getForEntity

class VersionTests : SecureIntegrationTests()
{
    @Test
    fun `can get version without logging in`()
    {
        val responseEntity = testRestTemplate.getForEntity<String>("/meta/version")

        assertSuccess(responseEntity, null)
        val body = ObjectMapper().readTree(responseEntity.body)
        assertThat(body["data"].has("commit")).isTrue()
    }
}
