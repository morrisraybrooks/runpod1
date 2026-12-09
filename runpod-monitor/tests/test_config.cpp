// Tests for the config parser and the two money-critical rules in PodInfo.
//
// The parser is tested because its failure mode is silent: a mistyped line
// does not crash, it just leaves a model or a GPU missing from the picker,
// and the app looks broken for no visible reason.

#include <QtTest>
#include <QTemporaryDir>

#include "Config.h"
#include "RunpodApi.h"

class TestConfig : public QObject {
    Q_OBJECT

private slots:
    void parsesGpuAndModelLines();
    void ignoresCommentsAndJunk();
    void exitedPodStillCountsAsBilling();
    void terminatedPodDoesNotBill();
    void defaultTemplateParsesBackCleanly();
    void multiGpuPriceIsTheTotalNotPerCard();
    void diskIsSizedToTheModel();
    void endpointUrlFollowsRunpodProxyPattern();
    void imageModelsAreKeptSeparateFromLlmModels();
    void templateShipsVerifiedImageModels();
};

// The parser lives behind Config::load(), which reads a fixed path, so these
// drive the same logic through a temporary HOME. Pointing XDG_CONFIG_HOME at
// a QTemporaryDir keeps the real ~/.config/runpod-monitor.conf untouched --
// a test that clobbered the user's live API key would be worse than no test.
static Config loadFrom(const QString &contents, QTemporaryDir &dir)
{
    qputenv("XDG_CONFIG_HOME", dir.path().toUtf8());
    QFile f(dir.path() + "/runpod-monitor.conf");
    if (contents.isNull()) {
        f.remove();
    } else {
        // Not QVERIFY2: this helper returns a Config, and QVERIFY2 expands to
        // a bare `return`, which will not compile in a non-void function.
        if (!f.open(QIODevice::WriteOnly | QIODevice::Text)) {
            qFatal("could not write test config to %s", qPrintable(dir.path()));
        }
        QTextStream(&f) << contents;
        f.close();
    }
    return Config::load();
}

void TestConfig::parsesGpuAndModelLines()
{
    QTemporaryDir dir;
    const Config c = loadFrom(
        "apikey=secret\n"
        "disk=80\n"
        "context=65536\n"
        "maxprice=0.50\n"
        "gpu=NVIDIA RTX A6000|RTX A6000  48 GB|48|0.33\n"
        "model=Thing|repo/name|file.gguf|20\n", dir);

    QCOMPARE(c.apiKey, QStringLiteral("secret"));
    QCOMPARE(c.diskGb, 80);
    QCOMPARE(c.diskForModel(17.0), 80);   // explicit override wins over auto
    QCOMPARE(c.contextSize, 65536);
    QCOMPARE(c.maxPricePerHour, 0.50);

    QCOMPARE(c.gpus.size(), 1);
    QCOMPARE(c.gpus.at(0).id, QStringLiteral("NVIDIA RTX A6000"));
    QCOMPARE(c.gpus.at(0).vramGb, 48.0);
    QCOMPARE(c.gpus.at(0).pricePerHour, 0.33);   // one card, so total == per card
    QCOMPARE(c.gpus.at(0).count, 1);

    QCOMPARE(c.models.size(), 1);
    QCOMPARE(c.models.at(0).hfRepo, QStringLiteral("repo/name"));
    QCOMPARE(c.models.at(0).hfFile, QStringLiteral("file.gguf"));
    QCOMPARE(c.models.at(0).sizeGb, 20.0);
}

void TestConfig::ignoresCommentsAndJunk()
{
    QTemporaryDir dir;
    const Config c = loadFrom(
        "# a comment\n"
        "\n"
        "   \n"
        "no-equals-sign\n"
        "=emptykey\n"
        "disk=notanumber\n"           // must fall back, not become 0
        "model=TooFewFields|onlyrepo\n" // must be dropped, not half-added
        "unknownkey=whatever\n"
        "gpu=Good|Label|24|0.22\n", dir);

    QCOMPARE(c.diskGb, 0);           // the default (auto) survived the bad value
    QCOMPARE(c.models.size(), 0);
    QCOMPARE(c.gpus.size(), 1);
}

void TestConfig::exitedPodStillCountsAsBilling()
{
    // The whole point of the app: an EXITED pod is NOT free. Its disk is
    // still allocated and still charged until the pod is terminated.
    PodInfo p;
    p.status = QStringLiteral("EXITED");
    QVERIFY(p.isBilling());
    QVERIFY(!p.isRunning());
}

void TestConfig::terminatedPodDoesNotBill()
{
    PodInfo p;
    p.status = QStringLiteral("TERMINATED");
    QVERIFY(!p.isBilling());

    PodInfo none;
    QVERIFY(!none.isBilling());      // no pod at all is also not billing
}

void TestConfig::defaultTemplateParsesBackCleanly()
{
    // The shipped template is the first thing a new user sees. If it does not
    // round-trip through the parser, the app opens with empty pickers.
    QTemporaryDir dir;
    const Config c = loadFrom(Config::defaultFileContents(), dir);
    QCOMPARE(c.gpus.size(), 7);
    QCOMPARE(c.models.size(), 6);
    QCOMPARE(c.cloud, QStringLiteral("SECURE"));  // a deliberate choice, not a default
    QVERIFY(c.apiKey.isEmpty());     // template must never ship a key
}

void TestConfig::multiGpuPriceIsTheTotalNotPerCard()
{
    // The config quotes per card because Runpod does. Everything shown to the
    // user must be the total: a 4-card pod reading $0.33/hr instead of $1.32
    // is the exact mistake this app exists to prevent.
    QTemporaryDir dir;
    const Config c = loadFrom(
        "gpu=NVIDIA RTX A6000|4x RTX A6000  192 GB|192|0.33|4\n", dir);

    QCOMPARE(c.gpus.size(), 1);
    const GpuChoice &g = c.gpus.at(0);
    QCOMPARE(g.count, 4);
    QCOMPARE(g.vramGb, 192.0);
    QVERIFY(qAbs(g.pricePerHour - 1.32) < 0.0001);   // total
    QVERIFY(qAbs(g.perCardPrice() - 0.33) < 0.0001); // and back again
}

void TestConfig::diskIsSizedToTheModel()
{
    // Over-asking is not free: a 200 GB container disk for a 17 GB model
    // restricts the pod to hosts with that much spare, and the create fails
    // with what looks like a GPU shortage.
    QTemporaryDir dir;
    const Config c = loadFrom("disk=0\n", dir);

    QCOMPARE(c.diskForModel(17.0),  40);   // 17*1.4+15 = 38, below the 40 floor
    QCOMPARE(c.diskForModel(43.0),  75);   // 43*1.4+15 = 75
    QCOMPARE(c.diskForModel(142.0), 213);  // the 235B at Q4 still fits
    QVERIFY(c.diskForModel(1.0) >= 40);                // never silly-small
}

void TestConfig::endpointUrlFollowsRunpodProxyPattern()
{
    // Runpod returns ports as they were requested ("8080/http"), never as an
    // ip/port mapping, and proxies them at a derived hostname. An earlier
    // build looked for a mapping, found none, and showed no endpoint for a
    // pod that was serving correctly.
    PodInfo p;
    QVERIFY(p.endpointUrl().isEmpty());          // nothing without an id

    p.id = QStringLiteral("abc123");
    QVERIFY(p.endpointUrl().isEmpty());          // nor without an http port

    p.httpPort = 8080;
    QCOMPARE(p.endpointUrl(),
             QStringLiteral("https://abc123-8080.proxy.runpod.net"));
}

void TestConfig::imageModelsAreKeptSeparateFromLlmModels()
{
    // Same line format, different list. If these merged, the LLM picker could
    // offer a diffusion checkpoint to llama-server: it would start, fail to
    // parse it, and bill the whole time.
    QTemporaryDir dir;
    const Config c = loadFrom(
        "model=An LLM|repo/llm|llm.gguf|17\n"
        "imagemodel=A Checkpoint|repo/img|img.safetensors|6.94\n"
        "imageport=7861\n", dir);

    QCOMPARE(c.models.size(), 1);
    QCOMPARE(c.imageModels.size(), 1);
    QCOMPARE(c.models.at(0).hfFile,      QStringLiteral("llm.gguf"));
    QCOMPARE(c.imageModels.at(0).hfFile, QStringLiteral("img.safetensors"));
    QCOMPARE(c.imagePort, 7861);

    // A 13.7 GB checkpoint must still get a disk that can hold it plus the
    // CUDA image.
    QVERIFY(c.diskForModel(13.71) >= 34);
}

void TestConfig::templateShipsVerifiedImageModels()
{
    QTemporaryDir dir;
    const Config c = loadFrom(Config::defaultFileContents(), dir);
    QCOMPARE(c.imageModels.size(), 5);
    QCOMPARE(c.imagePort, 7861);

    // Every shipped checkpoint must name a real file. The V18 one is spelled
    // _F16 while every other version in that repo is _FP16; a "tidy-up" to
    // match the others would 404 after the pod has started billing.
    bool foundV18 = false;
    for (const ModelChoice &m : c.imageModels) {
        QVERIFY(!m.hfRepo.isEmpty());
        QVERIFY(m.hfFile.endsWith(QStringLiteral(".safetensors")));
        QVERIFY(m.sizeGb > 1.0);
        if (m.hfFile.contains(QStringLiteral("V18.0_F16")))
            foundV18 = true;
    }
    QVERIFY2(foundV18, "V18 f16 must stay spelled _F16, not _FP16");
}

QTEST_MAIN(TestConfig)
#include "test_config.moc"
