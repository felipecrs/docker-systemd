variable "IMAGE" {
  description = "Image repository to tag, dind goes in the one suffixed with -dind"
  type        = string
  default     = "ghcr.io/felipecrs/systemd"
}

variable "PLATFORMS" {
  description = "Platforms to build for, defaults to the local one"
  type        = list(string)
  default     = []
}

variable "SYSTEMD_REVISION" {
  description = "systemd commit to build, defaults to the one in the Dockerfile; set SYSTEMD_VERSION too"
  type        = string
  default     = null
  validation {
    condition     = SYSTEMD_REVISION == null ? true : can(regex("^[0-9a-f]{40}$", SYSTEMD_REVISION))
    error_message = "SYSTEMD_REVISION must be a full commit SHA."
  }
}

variable "SYSTEMD_VERSION" {
  description = "Release of the systemd revision in the Dockerfile, for the tags"
  type        = string
  # updated by renovate together with the revision
  default = "v263"
}

variable "SOURCE_TAG" {
  description = "Tag of the image with the sources, which the NOTICE files name; set by ci when publishing"
  type        = string
  default     = ""
}

variable "VARIANTS" {
  description = "Distros and their tags, the first being the stage in the Dockerfile"
  type        = list(object({ distro = string, tags = list(string) }))
  default = [
    { distro = "debian", tags = ["trixie", "latest"] },
    { distro = "debian", tags = ["bookworm"] },
    { distro = "ubuntu", tags = ["resolute"] },
    { distro = "ubuntu", tags = ["noble"] },
    { distro = "ubuntu", tags = ["jammy"] },
    { distro = "alpine", tags = ["alpine3.25", "alpine"] },
    { distro = "alpine", tags = ["alpine3.24"] },
    { distro = "alpine", tags = ["alpine3.23"] },
    { distro = "alpine", tags = ["alpine3.22"] },
  ]
}

variable "DOCKER_VERSIONS" {
  description = "Versions of docker for dind, the first also gets the unversioned tags"
  type        = list(string)
  # renovate: datasource=docker depName=docker
  default = ["29.10.2"]
}

# as in the docker official images, such as 29.10.0-trixie, 29, and trixie
function "version_tags" {
  params = [versions, tags]
  result = flatten([
    for version in versions : [
      for tag in tags : join("-", compact([version, tag == "latest" && version != "" ? "" : tag]))
    ]
  ])
}

# such as trixie, 263-trixie, and 263
function "systemd_tags" {
  params = [tags]
  result = [
    for tag in version_tags(distinct([
      "",
      trimprefix(SYSTEMD_VERSION, "v"),
      split(".", trimprefix(SYSTEMD_VERSION, "v"))[0],
    ]), tags) : "${IMAGE}:${tag}"
  ]
}

function "metadata" {
  params = [title]
  result = {
    "org.opencontainers.image.source" = "https://github.com/felipecrs/docker-systemd"
    "org.opencontainers.image.title"  = title
  }
}

group "default" {
  targets = ["bin", "passt", "images"]
}

# everything that is tested
group "images" {
  targets = ["image", "dind", "source"]
}

target "_common" {
  args = {
    SYSTEMD_REVISION = SYSTEMD_REVISION
    SOURCE_IMAGE     = SOURCE_TAG == "" ? "" : "${IMAGE}:${SOURCE_TAG}"
  }
  platforms = PLATFORMS
  policy    = [{ filename = "policy.rego" }]
}

target "bin" {
  description = "Only the static binary"
  inherits    = ["_common"]
  target      = "bin"
  tags        = systemd_tags(["bin"])
  labels      = metadata("systemd")
  annotations = [for k, v in metadata("systemd") : "index,manifest:${k}=${v}"]
}

target "passt" {
  description = "Only the static binary of passt, for dind"
  inherits    = ["_common"]
  dockerfile  = "passt/Dockerfile"
  target      = "bin"
  tags        = ["ghcr.io/felipecrs/passt:bin"]
  labels      = metadata("passt")
  annotations = [for k, v in metadata("passt") : "index,manifest:${k}=${v}"]
}

target "image" {
  matrix = {
    variant = VARIANTS
  }
  name        = replace(variant.tags[0], ".", "-")
  description = "systemd on ${variant.tags[0]}"
  inherits    = ["_common"]
  target      = "image"
  args = {
    VARIANT = variant.tags[0]
  }
  tags        = systemd_tags(variant.tags)
  labels      = metadata("systemd on ${variant.tags[0]}")
  annotations = [for k, v in metadata("systemd on ${variant.tags[0]}") : "index,manifest:${k}=${v}"]
}

target "dind" {
  matrix = {
    variant = VARIANTS
    version = DOCKER_VERSIONS
  }
  name        = replace("dind-${version}-${variant.tags[0]}", ".", "-")
  description = "systemd and docker ${version} on ${variant.tags[0]}"
  inherits    = ["_common"]
  dockerfile  = "dind/Dockerfile"
  target      = variant.distro
  contexts = {
    systemd = "target:${replace(variant.tags[0], ".", "-")}"
    passt   = "target:passt"
  }
  args = {
    DOCKER_VERSION = version
  }
  tags = [
    for tag in version_tags(concat(
      [version, regex("^[0-9]+[.][0-9]+", version), split(".", version)[0]],
      version == DOCKER_VERSIONS[0] ? [""] : [],
    ), variant.tags) : "${IMAGE}-dind:${tag}"
  ]
  labels      = metadata("systemd and docker ${version} on ${variant.tags[0]}")
  annotations = [for k, v in metadata("systemd and docker ${version} on ${variant.tags[0]}") : "index,manifest:${k}=${v}"]
}

# the stages with the sources, for the image with them
target "systemd-source" {
  inherits = ["_common"]
  target   = "source"
}

target "passt-source" {
  inherits   = ["_common"]
  dockerfile = "passt/Dockerfile"
  target     = "source"
}

target "source" {
  description = "Sources of the binaries, as their licenses require"
  inherits    = ["_common"]
  dockerfile  = "source/Dockerfile"
  contexts = {
    bin            = "target:bin"
    passt          = "target:passt"
    systemd-source = "target:systemd-source"
    passt-source   = "target:passt-source"
  }
  tags        = ["${IMAGE}:${SOURCE_TAG == "" ? "source" : SOURCE_TAG}"]
  labels      = metadata("systemd sources")
  annotations = [for k, v in metadata("systemd sources") : "index,manifest:${k}=${v}"]
}

target "check" {
  matrix = {
    dockerfile = ["Dockerfile", "dind/Dockerfile", "passt/Dockerfile", "source/Dockerfile"]
  }
  name        = "check-${replace(dockerfile, "/", "-")}"
  description = "Lint ${dockerfile}"
  dockerfile  = dockerfile
  call        = "check"
}
