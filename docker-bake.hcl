// Central build inputs. DHI and Go tags are intentionally mutable minor-version
// tags; every build pulls current layers so routine builds receive security fixes.
// Override any variable at the command line or through the build environment.
variable "GO_BUILD" {
  default = "docker.io/library/golang:1.26-alpine"
}

variable "OPENAPPSEC_SOURCE" {
  default = "ghcr.io/openappsec/agent-unified@sha256:94d669cad15b40b4bef568abb0b00b09823b98276fa9c7154ae60961184a096e"
}

variable "DHI_BUILD" {
  default = "dhi.io/alpine-base:3.24-dev"
}

variable "DHI_RUNTIME" {
  default = "dhi.io/alpine-base:3.24"
}

target "waf" {
  context    = "docker/waf"
  dockerfile = "Dockerfile"
  pull       = true
  args = {
    GO_BUILD         = GO_BUILD
    OPENAPPSEC_SOURCE = OPENAPPSEC_SOURCE
    DHI_BUILD        = DHI_BUILD
    DHI_RUNTIME      = DHI_RUNTIME
  }
  tags = ["openappsec-rootless-waf:local"]
}

target "status-ui" {
  context    = "docker/status-ui"
  dockerfile = "Dockerfile"
  pull       = true
  args = {
    GO_BUILD = GO_BUILD
  }
  tags = ["openappsec-rootless-waf-status:local"]
}
