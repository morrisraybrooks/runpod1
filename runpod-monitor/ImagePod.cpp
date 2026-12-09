#include "ImagePod.h"

namespace {
// Where the checkpoint is written inside the container. /models is on the
// container disk, which is why diskForModel() has to cover the checkpoint
// size -- a 13.7 GB fp32 download onto a 40 GB disk is fine, onto a 20 GB
// one is not.
const char *const kModelDir  = "/models";
const char *const kModelFile = "/models/checkpoint.safetensors";

// sd-server binds here, loopback only. nginx owns the port Runpod proxies to
// and is the only thing that talks to it. See the note in bootstrap().
const int kInternalPort = 7862;
} // namespace

namespace ImagePod {

QString image()
{
    // Pinned to the branch tag rather than a digest so a rebuild with fixes
    // is picked up; there is no :latest on this repo (verified: 404).
    return QStringLiteral("ghcr.io/leejet/stable-diffusion.cpp:master-cuda");
}

QString downloadUrl(const ImagePodSpec &s)
{
    if (!s.isValid())
        return QString();
    return QStringLiteral("https://huggingface.co/%1/resolve/main/%2")
            .arg(s.hfRepo, s.hfFile);
}

QStringList serverArgs(const ImagePodSpec &s)
{
    Q_UNUSED(s)
    // Loopback and an INTERNAL port: nginx is the only client, and it runs in
    // the same container. Nothing outside reaches sd-server directly, which is
    // what makes the Host header predictable.
    return QStringList{
        QStringLiteral("-m"),            QLatin1String(kModelFile),
        QStringLiteral("--listen-ip"),   QStringLiteral("127.0.0.1"),
        QStringLiteral("--listen-port"), QString::number(kInternalPort),
        QStringLiteral("--threads"),     QString::number(s.threads),
        QStringLiteral("--fa"),
        QStringLiteral("--rng"),         QStringLiteral("cuda"),
        QStringLiteral("--clip-skip"),   QString::number(s.clipSkip),
        QStringLiteral("--diffusion-conv-direct"),
        QStringLiteral("--vae-conv-direct"),
        QStringLiteral("--lora-model-dir"), QStringLiteral("/models/loras"),
    };
}

QString bootstrap(const ImagePodSpec &s)
{
    if (!s.isValid())
        return QString();

    const QString url = downloadUrl(s);

    // WHY NGINX IS HERE -- the 403 that cost three live pods.
    //
    // sd-server refuses any request unless it recognises the Host header
    // (examples/server/server_access.cpp):
    //
    //   if (host == "localhost" || host == listen_ip) return true;
    //   ...or host parses as a bare IP literal
    //   ...or "http://"+host / "https://"+host is in --cors-origins
    //
    // Runpod reaches the pod through its own proxy, and the Host that arrives
    // is NOT the listen address. Two attempts at naming that host in
    // --cors-origins failed: the match is an exact std::find with no
    // wildcards, and what the proxy actually sends could not be observed from
    // outside the pod.
    //
    // So instead of guessing it, this removes the variable. nginx owns the
    // public port, forwards to sd-server on loopback, and rewrites Host to
    // "localhost" -- which is accepted unconditionally. It also clears Origin
    // and Sec-Fetch-Site, because the same function rejects a request whose
    // Origin does not match, and rejects outright if either header appears
    // more than once (a thing a proxy chain can easily do).
    //
    // The result does not depend on the pod id, on RUNPOD_POD_ID, or on what
    // Runpod puts in Host. That is the point.
    const QString conf = QStringLiteral(
        "server {\\n"
        "  listen %1 default_server;\\n"
        "  client_max_body_size 512m;\\n"           // img2img sends base64 images
        "  location / {\\n"
        "    proxy_pass http://127.0.0.1:%2;\\n"
        "    proxy_http_version 1.1;\\n"
        "    proxy_set_header Host localhost;\\n"   // the whole fix
        "    proxy_set_header Origin \"\";\\n"
        "    proxy_set_header Sec-Fetch-Site \"\";\\n"
        "    proxy_read_timeout 900s;\\n"           // a big image takes minutes
        "    proxy_send_timeout 900s;\\n"
        "    proxy_buffering off;\\n"               // keep progress streaming
        "  }\\n"
        "}\\n").arg(s.port).arg(kInternalPort);

    QStringList sh;
    sh << QStringLiteral("set -e");
    // The runtime image carries only libgomp1: no curl, and no nginx.
    sh << QStringLiteral("apt-get update -qq");
    sh << QStringLiteral("apt-get install -y -qq --no-install-recommends "
                         "curl ca-certificates nginx zstd");
    sh << QStringLiteral("mkdir -p %1 %1/loras").arg(QLatin1String(kModelDir));
    sh << QStringLiteral("echo '--- fetching %1 ---'").arg(s.hfFile);
    // -f so a 404 fails here rather than writing an HTML error page to the
    // checkpoint path and surfacing much later as an unreadable model.
    sh << QStringLiteral("curl -fL --retry 3 --retry-delay 5 -o %1 '%2'")
          .arg(QLatin1String(kModelFile), url);
    // Ubuntu ships a default site on :80; harmless, but removed so the only
    // server block in play is this one.
    // LoRAs, if an archive was configured. Fetched AFTER the checkpoint so a
    // broken LoRA URL does not waste the big download, and tolerated on
    // failure: no LoRAs is a working server, and killing the pod over them
    // would throw away the checkpoint that already succeeded.
    if (!s.loraUrl.isEmpty()) {
        sh << QStringLiteral("echo '--- fetching LoRAs ---'");
        sh << QStringLiteral(
                "{ curl -fL --retry 3 -o /tmp/loras.bin '%1' && "
                "case '%1' in "
                "*.tar.zst) tar --zstd -xf /tmp/loras.bin -C /models/loras ;; "
                "*.tar.gz|*.tgz) tar -xzf /tmp/loras.bin -C /models/loras ;; "
                "*.tar) tar -xf /tmp/loras.bin -C /models/loras ;; "
                "*.safetensors) mv /tmp/loras.bin /models/loras/lora.safetensors ;; "
                "*) echo 'unknown LoRA archive type, skipping' ;; "
                "esac && rm -f /tmp/loras.bin && "
                "echo \"--- LoRAs: $(find /models/loras -name '*.safetensors' | wc -l) ---\"; } "
                "|| echo '--- LoRA fetch FAILED, continuing without them ---'")
              .arg(s.loraUrl);
    }

    sh << QStringLiteral("rm -f /etc/nginx/sites-enabled/default");
    sh << QStringLiteral("printf '%1' > /etc/nginx/conf.d/sd.conf").arg(conf);
    sh << QStringLiteral("nginx -t");          // fail loudly on a bad config
    sh << QStringLiteral("nginx");             // daemonises
    sh << QStringLiteral("echo '--- nginx up on %1 -> sd-server %2 ---'")
          .arg(s.port).arg(kInternalPort);
    sh << QStringLiteral("echo '--- starting sd-server ---'");
    // exec so a Runpod stop signal reaches sd-server, not the wrapper shell.
    sh << QStringLiteral("exec /sd-server %1").arg(serverArgs(s).join(QLatin1Char(' ')));

    return sh.join(QStringLiteral(" && "));
}

QStringList command(const ImagePodSpec &s)
{
    const QString script = bootstrap(s);
    if (script.isEmpty())
        return {};
    return { QStringLiteral("/bin/sh"), QStringLiteral("-c"), script };
}

} // namespace ImagePod
