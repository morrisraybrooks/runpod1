// Dev-only: print the create-pod body the app would send for an image pod.
//
// Exists so a live test exercises the REAL ImagePod code rather than a
// hand-copied shell string that might drift from it. Prints JSON on stdout;
// it never talks to Runpod and never sees the API key.
#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QTextStream>

#include "Config.h"
#include "ImagePod.h"

int main(int argc, char *argv[])
{
    QCoreApplication app(argc, argv);
    const Config cfg = Config::load();

    const int idx = argc > 1 ? QString::fromLocal8Bit(argv[1]).toInt() : 0;
    const QString gpuId = argc > 2 ? QString::fromLocal8Bit(argv[2])
                                   : QStringLiteral("NVIDIA A40");
    const QString name  = argc > 3 ? QString::fromLocal8Bit(argv[3])
                                   : QStringLiteral("runpod-livetest");

    QTextStream err(stderr);
    if (idx < 0 || idx >= cfg.imageModels.size()) {
        err << "no imagemodel at index " << idx << "\n";
        return 2;
    }
    const ModelChoice m = cfg.imageModels.at(idx);

    ImagePodSpec spec;
    spec.hfRepo = m.hfRepo;
    spec.hfFile = m.hfFile;
    spec.port   = cfg.imagePort;

    QJsonObject gpu;
    gpu.insert(QStringLiteral("id"), gpuId);
    gpu.insert(QStringLiteral("count"), 1);

    QJsonArray ep;
    for (const QString &e : ImagePod::command(spec))
        ep.append(e);

    QJsonObject body;
    body.insert(QStringLiteral("name"), name);
    body.insert(QStringLiteral("image"), ImagePod::image());
    body.insert(QStringLiteral("gpu"), gpu);
    body.insert(QStringLiteral("disk"), cfg.diskForModel(m.sizeGb));
    body.insert(QStringLiteral("cloud"), cfg.cloud);
    body.insert(QStringLiteral("ports"),
                QJsonArray{ QStringLiteral("%1/http").arg(spec.port) });
    body.insert(QStringLiteral("entrypoint"), ep);
    // args deliberately absent: it conflicts with entrypoint.

    err << "model: " << m.label << "  (" << m.sizeGb << " GB)\n"
        << "disk:  " << cfg.diskForModel(m.sizeGb) << " GB\n";
    QTextStream(stdout) << QJsonDocument(body).toJson(QJsonDocument::Compact) << "\n";
    return 0;
}
