package org.imperial.mrc.hint.controllers

import org.imperial.mrc.hint.BuildInfo
import org.imperial.mrc.hint.models.SuccessResponse
import org.imperial.mrc.hint.models.asResponseEntity
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.ResponseBody
import org.springframework.web.bind.annotation.RestController

// Which build of hint is running. Doesn't need a login, so the deploy can check that a new version is serving
@RestController
@RequestMapping("/meta")
class VersionController(private val buildInfo: BuildInfo)
{
    @GetMapping("/version")
    @ResponseBody
    fun version(): ResponseEntity<String>
    {
        return SuccessResponse(mapOf("commit" to buildInfo.commit)).asResponseEntity()
    }
}
