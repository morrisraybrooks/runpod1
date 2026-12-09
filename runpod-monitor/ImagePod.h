#pragma once

// Builds the container command that turns the official stable-diffusion.cpp
// image into an image-generation server on a rented GPU.
//
// WHY THIS IS NOT AS SIMPLE AS THE LLM SIDE
// -----------------------------------------
// llama-server takes -hf <repo> --hf-file <file> and downloads the weights
// itself, so the LLM pod needs no shell at all. sd-server has no equivalent:
// -m takes a PATH. The checkpoint therefore has to be on disk before the
// server starts, which means the container command is a small shell script
// (fetch, then exec) rather than a plain argument list.
//
// The runtime stage of docker/Dockerfile.cuda installs only libgomp1 on top
// of nvidia/cuda:*-runtime-ubuntu. There is no curl and no wget, so the
// script installs curl before it can fetch anything. Verified by reading the
// Dockerfile, not assumed.
//
// Image: ghcr.io/leejet/stable-diffusion.cpp:master-cuda
//   - confirmed present on GHCR for linux/amd64 (2026-12-04)
//   - ships BOTH /sd-cli and /sd-server
//   - ENTRYPOINT is /sd-cli, so the entrypoint MUST be overridden; leaving it
//     alone would pass the server flags to the one-shot CLI, which would
//     generate a single image and exit, and the pod would look like it had
//     crashed for no reason.

#include <QString>
#include <QStringList>

struct ImagePodSpec {
    QString hfRepo;        // e.g. "cyberdelia/CyberRealisticPony"
    QString hfFile;        // e.g. "CyberRealisticPony_V18.0_F16.safetensors"
    int     port = 7861;   // matches the Jetson UI's SD_SERVER_PORT default
    int     clipSkip = 2;  // 2 for SDXL/Pony, as the Jetson uses
    int     threads = 8;   // datacenter CPUs, not the Jetson's 6 cores

    // Optional archive of LoRAs the pod fetches at startup. Empty = none.
    // A URL, never a local path: see Config.h for why uploading per pod is
    // not an option on this uplink.
    QString loraUrl;

    bool isValid() const { return !hfRepo.isEmpty() && !hfFile.isEmpty(); }
};

namespace ImagePod {

// The container image that holds sd-server.
QString image();

// The COMPLETE entrypoint array: {"/bin/sh", "-c", <bootstrap script>}.
//
// Returned as one value, and the script is NOT passed separately as args,
// because the v2 API rejects both together:
//
//   400  "`args` conflicts with `entrypoint`/`cmd`; they encode the same
//         field and must describe the same command"
//
// Caught by validating the body against the live API with a deliberately
// bogus GPU id, which costs nothing. Keeping the script inside this one
// array makes that conflict impossible to reintroduce.
QStringList command(const ImagePodSpec &s);

// The https URL the checkpoint is fetched from.
QString downloadUrl(const ImagePodSpec &s);

// sd-server's own arguments, without the binary.
//
// Deliberately does NOT carry the Jetson's memory workarounds
// (--offload-to-cpu, --clip-on-cpu, --vae-on-cpu, --max-vram, --vae-tiling).
// Those exist because the Orin shares 7.6 GB between CPU and GPU; on a 48 GB
// card they would move work to the CPU and make a fast GPU slow for no
// reason.
QStringList serverArgs(const ImagePodSpec &s);

// The whole command passed as one string to /bin/sh -c.
QString bootstrap(const ImagePodSpec &s);

} // namespace ImagePod
