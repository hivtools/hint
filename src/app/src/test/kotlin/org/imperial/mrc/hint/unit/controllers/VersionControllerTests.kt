package org.imperial.mrc.hint.unit.controllers

import com.fasterxml.jackson.databind.ObjectMapper
import org.assertj.core.api.Assertions.assertThat
import org.imperial.mrc.hint.BuildInfo
import org.imperial.mrc.hint.controllers.VersionController
import org.junit.jupiter.api.Test
import org.springframework.http.HttpStatus

class VersionControllerTests
{
    private fun buildInfo(commit: String?) = object : BuildInfo
    {
        override val commit = commit
    }

    @Test
    fun `returns the commit hint was built from`()
    {
        val sut = VersionController(buildInfo("5a18156dd282867d486584f1c4300e378d66e808"))

        val result = sut.version()

        assertThat(result.statusCode).isEqualTo(HttpStatus.OK)
        val body = ObjectMapper().readTree(result.body)
        assertThat(body["status"].asText()).isEqualTo("success")
        assertThat(body["data"]["commit"].asText()).isEqualTo("5a18156dd282867d486584f1c4300e378d66e808")
    }

    @Test
    fun `returns null commit when the build doesn't know it`()
    {
        val sut = VersionController(buildInfo(null))

        val body = ObjectMapper().readTree(sut.version().body)

        assertThat(body["data"]["commit"].isNull).isTrue()
    }
}
