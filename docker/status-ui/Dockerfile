# syntax=docker/dockerfile:1
ARG GO_BUILD

FROM ${GO_BUILD} AS build
WORKDIR /src
COPY docker/status-ui/main.go docker/status-ui/main_test.go ./
RUN --network=none GO111MODULE=off go test -v && \
    CGO_ENABLED=0 GO111MODULE=off go build -trimpath -ldflags='-s -w' -o /status-ui main.go

FROM scratch
COPY --from=build /status-ui /status-ui
USER 65532:65532
ENV STATUS_UI_BIND=:8081 WAF_METRICS_URL=http://waf:9465/metrics
EXPOSE 8081
ENTRYPOINT ["/status-ui"]
