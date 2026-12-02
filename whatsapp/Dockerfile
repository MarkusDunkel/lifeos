# syntax=docker/dockerfile:1
# The WhatsApp listener (see main.go): a small static binary beside the LifeOS worker.
FROM golang:1-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go ./
RUN CGO_ENABLED=0 go vet ./... \
    && CGO_ENABLED=0 go test ./... \
    && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /whatsapp .

FROM alpine:3
RUN apk add --no-cache ca-certificates tzdata \
    && addgroup -g 1000 lifeos && adduser -D -u 1000 -G lifeos lifeos
COPY --from=build /whatsapp /usr/local/bin/whatsapp
USER 1000:1000
ENTRYPOINT ["whatsapp"]
CMD ["run"]
