package org.imperial.mrc.hint

import org.springframework.stereotype.Component

interface BuildInfo
{
    // The git commit this build was made from, or null if it isn't known (e.g. a local build)
    val commit: String?
}

// CI passes the commit to the docker build, which sets it as GIT_SHA, see Dockerfile
@Component
class EnvBuildInfo : BuildInfo
{
    override val commit: String? = System.getenv("GIT_SHA")?.takeIf { it.isNotBlank() }
}
