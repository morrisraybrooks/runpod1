#pragma once

// Settings for Runpod Monitor, read from ~/.config/runpod-monitor.conf.
//
// Same flat key=value format jetson-monitor uses, for the same reason: it is
// editable in any text editor without knowing an API, and a bad line degrades
// to a default rather than crashing the app on launch.
//
// The API key is the one secret here. It is NOT stored in this repo and the
// file is chmod 600 on first write. A key grants create-pod rights, which
// means it can spend money, so it is treated like the HA token in ~/.ha_token.
//
// MODELS
// ------
// Each model line is:   model=<label>|<hf-repo>|<hf-file>|<approx GB>
// llama-server downloads straight from Hugging Face with -hf, so no model
// files ever live on this machine or in the pod image. That is why switching
// models is "destroy the pod, make a new one" rather than a file copy: the
// weights are pulled fresh each time at datacenter speed.

#include <QString>
#include <QVector>

struct ModelChoice {
    QString label;     // what the picker shows
    QString hfRepo;    // e.g. "bartowski/Some-Model-GGUF"
    QString hfFile;    // e.g. "Some-Model-Q4_K_M.gguf"
    double  sizeGb = 0;  // approximate download size, shown next to the label
    bool isValid() const { return !label.isEmpty() && !hfRepo.isEmpty(); }
};

struct GpuChoice {
    QString id;        // Runpod GPU type id, e.g. "NVIDIA RTX A6000"
    QString label;     // "2x RTX A6000  96 GB"
    double  vramGb = 0;        // TOTAL across all cards, not per card
    double  pricePerHour = 0;  // TOTAL per hour, not per card
    int     count = 1;         // how many of this card in one pod

    // Runpod prices and the catalog API both quote PER CARD. Everything the
    // user sees is the total, because the total is what gets charged. These
    // two convert between the views so the distinction cannot be fudged.
    double perCardPrice() const { return count > 0 ? pricePerHour / count : pricePerHour; }
    void setFromPerCard(double perCard) { pricePerHour = perCard * count; }
};

class Config {
public:
    // Reads the file if present. Missing file is not an error: every field
    // falls back to the default below, and the app opens on the setup screen
    // so the key can be pasted in.
    static Config load();

    // Writes apiKey back to the config file with 0600 permissions, leaving
    // all other lines untouched. Returns false if the file could not be
    // written, so the UI can say so instead of silently losing the key.
    bool saveApiKey(const QString &key);

    static QString configPath();

    QString apiKey;

    // Pods are named with this prefix so the app only ever touches its own.
    // A pod created by hand in the Runpod console is left alone, which is why
    // the prefix is a setting and not a constant -- change it and the app
    // stops seeing the old pods rather than destroying them.
    QString podPrefix = QStringLiteral("runpod");

    // SECURE, by Morris's decision on 2026-12-04, not as a default to be
    // tidied away later.
    //
    // COMMUNITY is roughly half the price, and the first build used it. In
    // practice its stock for 48 GB cards was NONE all afternoon -- four
    // create attempts failed with capacity errors while Secure had the same
    // A40 available at $0.59. A card you cannot rent has no price. Secure is
    // also real datacenters rather than other people's spare machines, which
    // matters more than the difference once this is being relied on.
    QString cloud = QStringLiteral("SECURE");

    // Container disk in GB, or 0 to size it from the chosen model.
    //
    // A fixed 200 was the first attempt and it was wrong: asking a community
    // host for a 200 GB container disk to hold a 17 GB model narrows the pool
    // to machines that have it free, and the create fails with a capacity
    // error that reads like the GPU was unavailable. Sizing to the model
    // keeps the pool wide. Set a number here only to override.
    int diskGb = 0;

    // Disk actually requested for a model of sizeGb: the weights, 40 percent
    // headroom for the download's temporary files, plus 15 GB for the CUDA
    // image. Floored at 40 GB because tiny disks fail in confusing ways.
    int diskForModel(double sizeGb) const;

    // Context window passed to llama-server. The whole point of renting is
    // that this can be far larger than the Jetson's 16384.
    int contextSize = 32768;

    // Spend guard. The app refuses to create a pod dearer than this, so a
    // mis-click on an H200 cannot happen. 0 disables the check.
    double maxPricePerHour = 2.50;

    // Warn when a pod has been up this long. Forgetting a running pod is the
    // single most expensive mistake available here, so the app nags.
    int warnAfterMinutes = 90;

    QVector<ModelChoice> models;        // LLM, loaded by llama-server
    QVector<GpuChoice>   gpus;

    // IMAGE models are kept in a SEPARATE list from LLM models even though
    // the struct is the same shape, because they are not interchangeable:
    // one is a GGUF for llama-server, the other a safetensors checkpoint for
    // sd-server, and they need different container images and entrypoints.
    // Merging the lists would let the picker offer a 14 GB diffusion model to
    // llama-server, which starts, fails to parse it, and bills while doing so.
    QVector<ModelChoice> imageModels;

    // Port sd-server listens on in the pod. 7861 matches the Jetson UI's own
    // SD_SERVER_PORT, so pointing that UI at a pod needs only the host
    // changed, not the port.
    int imagePort = 7861;

    // Optional archive of LoRAs for the pod to fetch at startup.
    //
    // It has to be a URL the POD can reach, not a local path: the camper
    // uploads at about 420 KB/s, so pushing 4.3 GB to each new pod would
    // take ~3 hours every time. Fetched from cloud storage instead, the pod
    // pulls it at datacenter speed in about a minute. The upload is paid
    // once, when the archive is first put there.
    //
    // Empty = no LoRAs on the pod, which is the default.
    QString loraUrl;

    // CODING TOOL (Qwen Coder) -----------------------------------------
    // When true, a TEXT pod boots llama-server AND the Qwen Coder web app
    // (github repo below) side by side, exposing a second http port. This
    // is the only way to put the tool on a pod: Runpod gives no shell, so
    // it has to go in at create time, same as the model does.
    bool    deployCoder = false;
    int     coderPort   = 8000;   // second http port the web UI listens on
    QString coderToken;           // login password; blank = pod makes a random one
    QString coderRepo =
        QStringLiteral("https://github.com/morrisraybrooks/runpod1.git");

    // True when there is enough here to talk to Runpod at all.
    bool isConfigured() const { return !apiKey.isEmpty(); }

    // Written on first run so there is something to edit rather than a blank
    // file and a guess about the format.
    static QString defaultFileContents();
};
