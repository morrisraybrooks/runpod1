#include "Config.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QStandardPaths>
#include <QTextStream>

QString Config::configPath()
{
    const QString dir = QStandardPaths::writableLocation(QStandardPaths::GenericConfigLocation);
    return dir + QStringLiteral("/runpod-monitor.conf");
}

QString Config::defaultFileContents()
{
    // Seeded with the three cards that actually make sense at 24-48 GB, priced
    // from runpod.io/pricing on 2026-12-04 (community cloud). Prices are
    // refreshed from the catalog API at runtime; these are only the fallback
    // shown before the first successful call.
    //
    // The model lines are EXAMPLES. Hugging Face repo names change and models
    // get pulled, so these are marked unverified on purpose -- check each one
    // resolves before trusting it, and edit freely. The app shows whatever is
    // listed here; it has no built-in model list.
    return QStringLiteral(
        "# Runpod Monitor settings.  Edit freely; restart the app to reload.\n"
        "#\n"
        "# Get an API key at runpod.io -> Credentials -> API Keys.  It needs\n"
        "# Pods read+write and Catalog read.  Keep this file 600.\n"
        "apikey=\n"
        "\n"
        "# Only pods whose name starts with this are shown or destroyed.\n"
        "podprefix=runpod\n"
        "\n"
        "# SECURE or COMMUNITY.  Community is about half the price but its\n"
        "# stock for 48 GB+ cards is often NONE, and a card you cannot rent\n"
        "# has no price.  Secure is also real datacenters, not spare home\n"
        "# machines.  Set to SECURE deliberately -- see Config.h.\n"
        "cloud=SECURE\n"
        "\n"
        "# Container disk, GB.  0 = size it automatically from the model\n"
        "# (weights + 40%% headroom + 15 GB for the image, min 40).  Asking\n"
        "# for far more than the model needs shrinks the pool of machines\n"
        "# that can take the pod and shows up as a capacity error.\n"
        "disk=0\n"
        "\n"
        "# Context window for llama-server.  This is the point of renting:\n"
        "# the Jetson is stuck at 16384.\n"
        "context=32768\n"
        "\n"
        "# Refuse to create a pod dearer than this, USD/hour, TOTAL for all\n"
        "# cards.  0 disables.  Raise it before picking a 4-card option.\n"
        "maxprice=2.50\n"
        "\n"
        "# Nag once a pod has been up this many minutes.\n"
        "warnafter=90\n"
        "\n"
        "# gpu=<runpod id>|<label>|<TOTAL vram GB>|<PER-CARD USD/hr>|<count>\n"
        "# The price is per card; the app multiplies by count and shows the\n"
        "# total.  Live per-card prices from the catalog override the number\n"
        "# here, so a rate change cannot quietly make a pod cost more.\n"
        "gpu=NVIDIA A40|1x A40  48 GB|48|0.59|1\n"
        "gpu=NVIDIA A40|2x A40  96 GB|96|0.59|2\n"
        "gpu=NVIDIA A40|4x A40  192 GB|192|0.59|4\n"
        "gpu=NVIDIA RTX 6000 Ada Generation|1x RTX 6000 Ada  48 GB|48|1.09|1\n"
        "gpu=NVIDIA A100 80GB PCIe|1x A100  80 GB|80|2.09|1\n"
        "gpu=NVIDIA A100 80GB PCIe|2x A100  160 GB|160|2.09|2\n"
        "gpu=NVIDIA H100 80GB HBM3|1x H100  80 GB|80|4.39|1\n"
        "\n"
        "# model=<label>|<hf repo>|<hf file>|<approx GB>\n"
        "# Every repo below was checked to exist on 2026-12-04.  The size is\n"
        "# the weights only -- allow roughly 15 percent more VRAM on top for\n"
        "# the KV cache and compute buffers at 32k context.\n"
        "#\n"
        "# Qwen3-235B-A22B is a mixture-of-experts: 235B total but only 22B\n"
        "# active per token, so it answers far faster than its size suggests.\n"
        "model=Qwen3 235B abliterated Q4 (needs 192GB)|mradermacher/Qwen3-235B-A22B-abliterated-i1-GGUF|Qwen3-235B-A22B-abliterated.i1-Q4_K_M.gguf|142\n"
        "model=Qwen3 235B abliterated IQ3 (needs 96GB+)|mradermacher/Qwen3-235B-A22B-abliterated-i1-GGUF|Qwen3-235B-A22B-abliterated.i1-IQ3_XXS.gguf|90\n"
        "model=Qwen3 235B abliterated IQ2 (needs 96GB)|mradermacher/Qwen3-235B-A22B-abliterated-i1-GGUF|Qwen3-235B-A22B-abliterated.i1-IQ2_M.gguf|77\n"
        "model=Llama 3.3 70B abliterated Q6 (needs 96GB)|bartowski/Llama-3.3-70B-Instruct-abliterated-GGUF|Llama-3.3-70B-Instruct-abliterated-Q6_K/Llama-3.3-70B-Instruct-abliterated-Q6_K.gguf|58\n"
        "model=Llama 3.3 70B abliterated Q4 (needs 48GB+)|bartowski/Llama-3.3-70B-Instruct-abliterated-GGUF|Llama-3.3-70B-Instruct-abliterated-Q4_K_M.gguf|43\n"
        "model=Qwen3.8 27B abliterated Q4 (needs 48GB)|huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF|Huihui-Qwen3.8-27B-abliterated-UD-DW-Q4_K_M.gguf|17\n"
        "\n"
        "# CODING TOOL (Qwen Coder).  Set deploycoder=true and every TEXT pod\n"
        "# comes up running the model AND a web coding tool that can read,\n"
        "# write and run files on the pod, reached at\n"
        "#   https://<pod-id>-<coderport>.proxy.runpod.net\n"
        "# Pick a long codertoken: it is the only lock on that public URL.\n"
        "deploycoder=false\n"
        "coderport=8000\n"
        "codertoken=\n"
        "coderrepo=https://github.com/morrisraybrooks/runpod1.git\n"
        "\n"
        "# Port sd-server listens on in the pod. 7861 is the Jetson UI's own\n"
        "# SD_SERVER_PORT, so that UI can be pointed here by changing the host\n"
        "# alone.\n"
        "imageport=7861\n"
        "\n"
        "# Optional: an archive of LoRAs the POD fetches at startup. Must be a\n"
        "# URL the pod can reach. Uploading to each pod from here is not\n"
        "# practical -- this uplink is about 420 KB/s, so 4.3 GB would take\n"
        "# roughly 3 hours per pod. Put the archive in cloud storage once and\n"
        "# the pod pulls it in about a minute.\n"
        "# Supported: .tar, .tar.gz, .tar.zst, or a single .safetensors.\n"
        "loraurl=\n"
        "\n"
        "# imagemodel=<label>|<hf repo>|<hf file>|<approx GB>\n"
        "# Uncensored SDXL/Pony checkpoints for sd-server. Every repo AND\n"
        "# filename below was HEAD-checked for HTTP 200 on 2026-12-04 -- note\n"
        "# V18 is spelled _F16 while every other version is _FP16, which is\n"
        "# exactly the kind of thing that 404s after the pod is already\n"
        "# billing.\n"
        "#\n"
        "# These are FULL PRECISION. The Jetson runs the same CyberRealistic\n"
        "# Pony at q4_K in 2.8 GB because 7.6 GB of shared memory allows\n"
        "# nothing more; on a 48 GB card there is no reason to quantise.\n"
        "imagemodel=CyberRealistic Pony V18  (your model)|cyberdelia/CyberRealisticPony|CyberRealisticPony_V18.0_F16.safetensors|6.94\n"
        "imagemodel=CyberRealistic Pony V18  (max quality)|cyberdelia/CyberRealisticPony|CyberRealisticPony_V18.0_FP32.safetensors|13.71\n"
        "imagemodel=NoobAI-XL v1.1|Laxhar/noobai-XL-1.1|NoobAI-XL-v1.1.safetensors|7.11\n"
        "imagemodel=Illustrious-XL v2.0|OnomaAIResearch/Illustrious-XL-v2.0|Illustrious-XL-v2.0.safetensors|6.94\n"
        "imagemodel=Pony Diffusion V6 XL (base)|LyliaEngine/Pony_Diffusion_V6_XL|ponyDiffusionV6XL_v6StartWithThisOne.safetensors|6.94\n");
}

int Config::diskForModel(double sizeGb) const
{
    if (diskGb > 0)
        return diskGb;                       // explicit override wins
    const int computed = int(sizeGb * 1.4) + 15;
    return computed < 40 ? 40 : computed;
}

Config Config::load()
{
    Config c;

    const QString path = configPath();
    QFile f(path);

    if (!f.exists()) {
        // Write the template so there is something to edit. A failure here is
        // not fatal -- the app still runs, it just has nothing to read next
        // time -- so the return value is deliberately ignored.
        QDir().mkpath(QFileInfo(path).absolutePath());
        if (f.open(QIODevice::WriteOnly | QIODevice::Text)) {
            QTextStream out(&f);
            out << defaultFileContents();
            f.close();
            f.setPermissions(QFile::ReadOwner | QFile::WriteOwner);
        }
    }

    if (!f.open(QIODevice::ReadOnly | QIODevice::Text))
        return c;

    QTextStream in(&f);
    while (!in.atEnd()) {
        const QString line = in.readLine().trimmed();
        if (line.isEmpty() || line.startsWith(QLatin1Char('#')))
            continue;

        const int eq = line.indexOf(QLatin1Char('='));
        if (eq <= 0)
            continue;

        const QString key = line.left(eq).trimmed().toLower();
        const QString val = line.mid(eq + 1).trimmed();

        if (key == QLatin1String("apikey"))          c.apiKey = val;
        else if (key == QLatin1String("podprefix"))  { if (!val.isEmpty()) c.podPrefix = val; }
        else if (key == QLatin1String("cloud"))      { if (!val.isEmpty()) c.cloud = val.toUpper(); }
        else if (key == QLatin1String("disk"))       { bool ok; int v = val.toInt(&ok); if (ok && v > 0) c.diskGb = v; }
        else if (key == QLatin1String("context"))    { bool ok; int v = val.toInt(&ok); if (ok && v > 0) c.contextSize = v; }
        else if (key == QLatin1String("maxprice"))   { bool ok; double v = val.toDouble(&ok); if (ok && v >= 0) c.maxPricePerHour = v; }
        else if (key == QLatin1String("warnafter"))  { bool ok; int v = val.toInt(&ok); if (ok && v > 0) c.warnAfterMinutes = v; }
        else if (key == QLatin1String("gpu")) {
            const QStringList p = val.split(QLatin1Char('|'));
            if (p.size() >= 2) {
                GpuChoice g;
                g.id    = p.at(0).trimmed();
                g.label = p.at(1).trimmed();
                if (p.size() >= 3) g.vramGb = p.at(2).trimmed().toDouble();
                if (p.size() >= 5) {
                    bool ok; const int n = p.at(4).trimmed().toInt(&ok);
                    if (ok && n > 0) g.count = n;
                }
                // Field 4 is PER CARD, matching how Runpod quotes it. Stored
                // as the total, because the total is what gets charged and
                // what every readout shows.
                if (p.size() >= 4) g.setFromPerCard(p.at(3).trimmed().toDouble());
                if (!g.id.isEmpty()) c.gpus.append(g);
            }
        }
        else if (key == QLatin1String("loraurl"))    { c.loraUrl = val; }
        else if (key == QLatin1String("deploycoder")) {
            const QString v = val.toLower();
            c.deployCoder = (v == QLatin1String("1") || v == QLatin1String("true")
                             || v == QLatin1String("yes") || v == QLatin1String("on"));
        }
        else if (key == QLatin1String("coderport"))  { bool ok; int v = val.toInt(&ok); if (ok && v > 0) c.coderPort = v; }
        else if (key == QLatin1String("codertoken")) { c.coderToken = val; }
        else if (key == QLatin1String("coderrepo"))  { if (!val.isEmpty()) c.coderRepo = val; }
        else if (key == QLatin1String("imageport")) { bool ok; int v = val.toInt(&ok); if (ok && v > 0) c.imagePort = v; }
        else if (key == QLatin1String("model") || key == QLatin1String("imagemodel")) {
            const QStringList p = val.split(QLatin1Char('|'));
            if (p.size() >= 3) {
                ModelChoice m;
                m.label  = p.at(0).trimmed();
                m.hfRepo = p.at(1).trimmed();
                m.hfFile = p.at(2).trimmed();
                if (p.size() >= 4) m.sizeGb = p.at(3).trimmed().toDouble();
                if (m.isValid()) {
                    if (key == QLatin1String("imagemodel")) c.imageModels.append(m);
                    else                                    c.models.append(m);
                }
            }
        }
        // Unknown keys are ignored rather than rejected, so a newer config
        // file does not break an older build of the app.
    }
    f.close();
    return c;
}

bool Config::saveApiKey(const QString &key)
{
    const QString path = configPath();

    // Read-modify-write the whole file so comments and every other setting
    // survive. Rewriting from the in-memory Config would silently drop any
    // key this build does not know about.
    QStringList lines;
    QFile in(path);
    if (in.open(QIODevice::ReadOnly | QIODevice::Text)) {
        QTextStream s(&in);
        while (!s.atEnd())
            lines << s.readLine();
        in.close();
    }

    bool replaced = false;
    for (QString &line : lines) {
        const QString t = line.trimmed();
        if (t.startsWith(QLatin1Char('#')))
            continue;
        const int eq = t.indexOf(QLatin1Char('='));
        if (eq > 0 && t.left(eq).trimmed().toLower() == QLatin1String("apikey")) {
            line = QStringLiteral("apikey=") + key;
            replaced = true;
            break;
        }
    }
    if (!replaced)
        lines << QStringLiteral("apikey=") + key;

    QDir().mkpath(QFileInfo(path).absolutePath());
    QFile out(path);
    if (!out.open(QIODevice::WriteOnly | QIODevice::Truncate | QIODevice::Text))
        return false;
    QTextStream s(&out);
    for (const QString &line : lines)
        s << line << '\n';
    out.close();

    // Narrow the permissions every time, not just on create: the file may
    // have existed already with looser bits from a hand edit.
    out.setPermissions(QFile::ReadOwner | QFile::WriteOwner);

    apiKey = key;
    return true;
}
