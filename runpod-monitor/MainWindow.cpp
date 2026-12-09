#include "MainWindow.h"

#include <QComboBox>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QHBoxLayout>
#include <QInputDialog>
#include <QLineEdit>
#include <QLabel>
#include <QMessageBox>
#include <QPushButton>
#include <QScrollArea>
#include <QStandardPaths>
#include <QTextStream>
#include <QTimer>
#include <QVBoxLayout>

#include "Theme.h"
#include "Ui.h"

namespace {

// Poll cadence. Runpod rate-limits, and a pod that is merely sitting there
// does not change, so the slow rate is deliberate. The fast rate only runs
// while something is in motion, where the user is actually waiting.
constexpr int kPollIdleMs = 60000;
constexpr int kPollBusyMs = 6000;

// llama.cpp's own CUDA server image. Chosen because the camper brain already
// runs llama-server: same flags, same /v1 endpoint, so the Jetson's proxy and
// tools work against a rented pod with no changes.
const char *const kImage = "ghcr.io/ggml-org/llama.cpp:server-cuda";

} // namespace

MainWindow::MainWindow(QWidget *parent)
    : QMainWindow(parent)
{
    m_cfg = Config::load();
    m_api = new RunpodApi(this);
    m_api->setApiKey(m_cfg.apiKey);

    buildUi();

    connect(m_api, &RunpodApi::podsReceived,     this, &MainWindow::onPodsReceived);
    connect(m_api, &RunpodApi::gpuTypesReceived, this, &MainWindow::onGpuTypesReceived);
    connect(m_api, &RunpodApi::podCreated,       this, &MainWindow::onPodCreated);
    connect(m_api, &RunpodApi::podTerminated,    this, &MainWindow::onPodTerminated);
    connect(m_api, &RunpodApi::failed,           this, &MainWindow::onApiFailed);

    m_clock = new QTimer(this);
    connect(m_clock, &QTimer::timeout, this, &MainWindow::tickClock);
    m_clock->start(1000);

    m_poll = new QTimer(this);
    connect(m_poll, &QTimer::timeout, this, &MainWindow::poll);
    m_poll->start(kPollIdleMs);

    if (!m_cfg.isConfigured()) {
        // Deferred so the window is painted before the dialog appears on top
        // of it; a modal over a grey rectangle looks like a crash.
        QTimer::singleShot(0, this, &MainWindow::askForApiKey);
    } else {
        poll();
        m_api->listGpuTypes();
    }

    applyState();
}

void MainWindow::buildUi()
{
    setWindowTitle(QStringLiteral("Runpod Monitor"));

    auto *central = new QWidget;
    central->setStyleSheet(QStringLiteral("background:%1;").arg(Theme::bgDeep.name()));
    setCentralWidget(central);

    auto *outer = new QVBoxLayout(central);
    outer->setContentsMargins(18, 10, 18, 10);
    outer->setSpacing(10);

    // --- header: title and the one number that matters --------------------
    auto *head = new QHBoxLayout;
    head->addWidget(Ui::makeLabel(QStringLiteral("RUNPOD"), Theme::display,
                                  Theme::textPrimary, true));
    head->addStretch();

    auto *totals = new QVBoxLayout;
    totals->setSpacing(0);
    totals->addWidget(Ui::makeLabel(QStringLiteral("TOTAL"), Theme::caption,
                                    Theme::textSecondary));
    m_total = Ui::makeLabel(QStringLiteral("$0.00/hr"), Theme::h1,
                            Theme::textPrimary, true);
    totals->addWidget(m_total);
    m_spent = Ui::makeLabel(QString(), Theme::caption, Theme::textSecondary);
    totals->addWidget(m_spent);
    head->addLayout(totals);
    outer->addLayout(head);

    // Strays are pods Runpod is charging for that no card owns -- pods from
    // the old single-pod version, or ones started on the Runpod website. They
    // get their own line because the whole point of this app is that nothing
    // bills invisibly.
    m_stray = Ui::makeLabel(QString(), Theme::body, Theme::stateWarn);
    m_stray->setWordWrap(true);
    m_stray->setVisible(false);
    outer->addWidget(m_stray);

    // --- the three cards ---------------------------------------------------
    // In a scroll area so the window stays usable on a small screen: three
    // cards are taller than one, and a window that will not fit cannot be
    // resized smaller than its contents.
    auto *scroll = new QScrollArea;
    scroll->setWidgetResizable(true);
    scroll->setFrameShape(QFrame::NoFrame);
    scroll->setStyleSheet(QStringLiteral("background:transparent;"));
    auto *holder = new QWidget;
    holder->setStyleSheet(QStringLiteral("background:transparent;"));
    auto *hv = new QVBoxLayout(holder);
    hv->setContentsMargins(0, 0, 0, 0);
    hv->setSpacing(10);

    for (Slots::Id id : Slots::all()) {
        auto *s = new PodSlot(id, m_cfg);
        connect(s, &PodSlot::startRequested,   this, &MainWindow::onStartRequested);
        connect(s, &PodSlot::destroyRequested, this, &MainWindow::onDestroyRequested);
        m_slots.insert(id, s);
        hv->addWidget(s);
    }
    hv->addStretch();
    scroll->setWidget(holder);
    outer->addWidget(scroll, 1);

    // --- message + refresh -------------------------------------------------
    QFont btnFont(QLatin1String(Theme::fontFamily));
    btnFont.setPixelSize(Theme::body);

    m_refreshBtn = new QPushButton(QStringLiteral("REFRESH"));
    m_refreshBtn->setFont(btnFont);
    m_refreshBtn->setStyleSheet(Ui::buttonStyle(Theme::interactive, false));
    m_refreshBtn->setCursor(Qt::PointingHandCursor);
    connect(m_refreshBtn, &QPushButton::clicked, this, &MainWindow::onRefreshClicked);

    // body, not caption. This line carries API errors, and a 14 px error is
    // unreadable by the one person who has to act on it.
    m_message = Ui::makeLabel(QString(), Theme::body, Theme::textSecondary);
    m_message->setWordWrap(true);

    auto *foot = new QHBoxLayout;
    foot->setSpacing(12);
    foot->addWidget(m_message, 1);
    foot->addWidget(m_refreshBtn);
    outer->addLayout(foot);

    // 985 is the usable height on this 1920x1080 screen (_NET_WORKAREA says
    // 989 once the top bar is taken off), and three cards need every pixel of
    // it. Shorter and the OTHER card's buttons fall below the fold, which
    // would hide a running pod -- the exact failure this layout exists to
    // prevent. The scroll area still covers a smaller screen.
    // 950, not 985. The work area is 989 px tall and the window manager adds
    // a ~32 px title bar on top of whatever is asked for, so 985 produced a
    // 1017 px window and the OTHER card's buttons fell off the bottom --
    // hiding a pod, which is the one thing this layout must not do.
    resize(640, 950);
}

ImagePodSpec MainWindow::imageSpec(const ModelChoice &m) const
{
    ImagePodSpec s;
    s.hfRepo  = m.hfRepo;
    s.hfFile  = m.hfFile;
    s.port    = m_cfg.imagePort;
    s.loraUrl = m_cfg.loraUrl;
    return s;
}

void MainWindow::askForApiKey()
{
    bool ok = false;
    const QString key = QInputDialog::getText(
        this,
        QStringLiteral("Runpod API key"),
        QStringLiteral(
            "Paste a Runpod API key.\n\n"
            "runpod.io  ->  Settings  ->  API Keys\n"
            "It needs pods:read, pods:write and catalog:read.\n\n"
            "Saved to %1 with owner-only permissions.")
            .arg(Config::configPath()),
        QLineEdit::Normal, QString(), &ok);

    if (!ok || key.trimmed().isEmpty())
        return;

    if (!m_cfg.saveApiKey(key.trimmed())) {
        m_message->setText(QStringLiteral("Could not write %1 — check permissions.")
                               .arg(Config::configPath()));
        return;
    }
    m_api->setApiKey(m_cfg.apiKey);
    m_message->setText(QStringLiteral("Key saved."));
    poll();
    m_api->listGpuTypes();
    applyState();
}

void MainWindow::onRefreshClicked()
{
    if (!m_cfg.isConfigured()) { askForApiKey(); return; }
    m_message->setText(QStringLiteral("Refreshing…"));
    poll();
    m_api->listGpuTypes();
}

void MainWindow::poll()
{
    if (m_cfg.isConfigured())
        m_api->listPods();
}

void MainWindow::onStartRequested(Slots::Id id)
{
    if (!m_cfg.isConfigured()) { askForApiKey(); return; }

    PodSlot *s = slot(id);
    if (!s || !s->pod().id.isEmpty())
        return;

    const bool isImage = (s->kind() == PodSlot::Kind::Image);
    const ModelChoice m = s->currentModel();
    const GpuChoice   g = s->currentGpu();

    if (!m.isValid() || g.id.isEmpty()) {
        m_message->setText(QStringLiteral("Add at least one %1 and one gpu= line to %2.")
            .arg(isImage ? QStringLiteral("imagemodel=") : QStringLiteral("model="),
                 Config::configPath()));
        return;
    }

    // Spend guard. Catches a mis-click on an expensive card before it costs
    // anything, which the Runpod console itself will not do.
    if (m_cfg.maxPricePerHour > 0 && g.pricePerHour > m_cfg.maxPricePerHour) {
        QMessageBox::warning(this, QStringLiteral("Too expensive"),
            QStringLiteral("%1 costs $%2/hr, over your $%3/hr limit.\n\n"
                           "Raise maxprice in %4 if you really want it.")
                .arg(g.label).arg(g.pricePerHour, 0, 'f', 2)
                .arg(m_cfg.maxPricePerHour, 0, 'f', 2).arg(Config::configPath()));
        return;
    }

    // The 15 percent is the LLM's KV cache and compute buffers at 32k
    // context. Diffusion has no KV cache; its overhead is latents and the VAE
    // working set, roughly flat and nothing like proportional to the
    // checkpoint, so the two kinds are sized by different rules.
    const double needed = isImage ? m.sizeGb + 8.0 : m.sizeGb * 1.15;
    if (g.vramGb > 0 && m.sizeGb > 0 && needed > g.vramGb) {
        if (QMessageBox::warning(this, QStringLiteral("Probably will not fit"),
                QStringLiteral(
                    "%1 needs about %2 GB of VRAM, but %3 has %4 GB.\n\n"
                    "It will most likely run out of memory AFTER downloading\n"
                    "%5 GB, which you will have paid for.\n\n"
                    "Start anyway?")
                    .arg(m.label).arg(needed, 0, 'f', 0)
                    .arg(g.label).arg(g.vramGb, 0, 'f', 0).arg(m.sizeGb, 0, 'f', 0),
                QMessageBox::Yes | QMessageBox::No, QMessageBox::No)
            != QMessageBox::Yes)
            return;
    }

    // Says which card this is for. With three slots the old wording ("Rent a
    // GPU?") would not tell him whether he was about to start the one he
    // meant, and starting the wrong kind has already cost a pod once.
    const double already = Slots::totalCost(m_pods);
    const QString body = QStringLiteral(
        "Start the %1 pod on %2 at $%3 per hour?\n\n"
        "%4:   %5\n"
        "Download: about %6 GB before it answers\n"
        "%7\n"
        "Disk:     %8 GB\n"
        "%9\n"
        "Billing starts as soon as the pod runs and does not stop\n"
        "until you press DESTROY.")
        .arg(Slots::title(id), g.label)
        .arg(g.pricePerHour, 0, 'f', 2)
        .arg(isImage ? QStringLiteral("Picture model") : QStringLiteral("Model"))
        .arg(m.label).arg(m.sizeGb, 0, 'f', 0)
        .arg(isImage ? QStringLiteral("Serves:   sd-server on port %1").arg(m_cfg.imagePort)
                     : QStringLiteral("Context:  %1 tokens").arg(m_cfg.contextSize))
        .arg(m_cfg.diskForModel(m.sizeGb))
        // Spelling out the new TOTAL is the whole reason for three slots: the
        // second pod is the one that gets forgotten.
        .arg(already > 0
             ? QStringLiteral("\nYou are already paying $%1/hr. This makes it $%2/hr.\n")
                   .arg(already, 0, 'f', 2).arg(already + g.pricePerHour, 0, 'f', 2)
             : QString());

    if (QMessageBox::question(this, QStringLiteral("Start pod"), body,
                              QMessageBox::Yes | QMessageBox::No, QMessageBox::No)
        != QMessageBox::Yes)
        return;

    m_pendingSlot = id;
    m_createInFlight = true;
    for (PodSlot *o : m_slots) o->setBusy(true);
    m_message->setText(QStringLiteral("Asking Runpod for a %1…").arg(g.label));

    const QString name = Slots::podName(m_cfg.podPrefix, id,
                                        QDateTime::currentDateTimeUtc());
    if (isImage) {
        const ImagePodSpec spec = imageSpec(m);
        // args is EMPTY on purpose. The whole command, script included, goes
        // in the entrypoint array: the API rejects args and entrypoint
        // together with "they encode the same field". See ImagePod.h.
        m_api->createPod(name, g.id, g.count, ImagePod::image(),
                         QStringList{},
                         m_cfg.diskForModel(m.sizeGb), m_cfg.cloud,
                         QStringList{QStringLiteral("%1/http").arg(spec.port)},
                         ImagePod::command(spec));
    } else {
        // TEXT pod is model-only -- reliable, exactly as it always was. The
        // coding tool runs on the ODROID and FOLLOWS this pod (see
        // writeBackendFile), so nothing extra is baked into the pod image and
        // a broken install can never take the model down with it.
        m_api->createPod(name, g.id, g.count, QLatin1String(kImage),
                         buildArgs(m), m_cfg.diskForModel(m.sizeGb), m_cfg.cloud,
                         QStringList{QStringLiteral("8080/http")});
    }
}

void MainWindow::onDestroyRequested(Slots::Id id)
{
    PodSlot *s = slot(id);
    if (!s || s->pod().id.isEmpty())
        return;
    const PodInfo p = s->pod();

    const qint64 secs = p.createdAt.isValid()
        ? p.createdAt.secsTo(QDateTime::currentDateTimeUtc()) : 0;

    if (QMessageBox::question(this, QStringLiteral("Destroy pod"),
            QStringLiteral(
                "Destroy the %1 pod (%2)?\n\n"
                "Ran for %3, costing about $%4.\n\n"
                "This stops its billing. Everything on the pod's disk is\n"
                "erased, including the downloaded model — starting again\n"
                "downloads it fresh.")
                .arg(Slots::title(id), p.name, Ui::humanDuration(secs))
                .arg(p.costPerHour * (double(secs) / 3600.0), 0, 'f', 2),
            QMessageBox::Yes | QMessageBox::No, QMessageBox::Yes)
        != QMessageBox::Yes)
        return;

    for (PodSlot *o : m_slots) o->setBusy(true);
    m_message->setText(QStringLiteral("Destroying the %1 pod…").arg(Slots::title(id)));
    m_api->terminatePod(p.id);
}

void MainWindow::onPodsReceived(const QVector<PodInfo> &pods)
{
    m_haveFirstReply = true;
    m_pods = pods;

    // Each card is handed the pod whose NAME says it belongs there. Nothing
    // is inferred from what the card was showing a moment ago, so a pod that
    // was started before the app was last closed goes back where it belongs.
    bool anyBusy = false;
    for (Slots::Id id : Slots::all()) {
        PodInfo found;
        for (const PodInfo &p : pods) {
            if (!p.isBilling())
                continue;
            if (Slots::belongsTo(p.name, m_cfg.podPrefix, id)) { found = p; break; }
        }
        slot(id)->setPod(found);
        if (!found.id.isEmpty() && !found.isRunning())
            anyBusy = true;
    }

    // Poll briskly only while something is actually moving.
    m_poll->setInterval(anyBusy ? kPollBusyMs : kPollIdleMs);

    applyState();
}

void MainWindow::onGpuTypesReceived(const QVector<GpuTypeInfo> &types)
{
    Q_UNUSED(types);
    // Live prices are not folded into the pickers: the config's numbers are
    // what the spend guard checks, and two sources of truth for a price is
    // how a limit gets silently bypassed.
}

void MainWindow::onPodCreated(const PodInfo &pod)
{
    m_createInFlight = false;
    for (PodSlot *o : m_slots) o->setBusy(false);
    slot(m_pendingSlot)->setPod(pod);
    m_poll->setInterval(kPollBusyMs);
    m_message->setText(QStringLiteral(
        "%1 pod created. It still has to download the model before it answers.")
        .arg(Slots::title(m_pendingSlot)));
    applyState();
    poll();
}

void MainWindow::onPodTerminated(const QString &podId)
{
    Q_UNUSED(podId);
    m_createInFlight = false;
    for (PodSlot *o : m_slots) o->setBusy(false);
    m_poll->setInterval(kPollIdleMs);
    m_message->setText(QStringLiteral("Destroyed. That pod's billing stopped."));
    // The card is cleared by the poll below rather than here: the pod list is
    // the authority on what is still running, and guessing ahead of it would
    // show "nothing running" for a pod that did not actually go away.
    poll();
}

// Appended to on every API failure. Without it the only record of why a pod
// did not start is a line of text that the next action overwrites.
static void logFailure(const QString &line)
{
    const QString dir = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation);
    QDir().mkpath(dir);
    QFile f(dir + QStringLiteral("/errors.log"));
    if (!f.open(QIODevice::Append | QIODevice::Text))
        return;
    QTextStream(&f) << QDateTime::currentDateTime().toString(Qt::ISODate)
                    << ' ' << line << '\n';
}

void MainWindow::onApiFailed(const QString &what, int httpStatus, const QString &message)
{
    logFailure(QStringLiteral("%1 http=%2 %3").arg(what).arg(httpStatus).arg(message));

    m_createInFlight = false;
    for (PodSlot *o : m_slots) o->setBusy(false);

    QString hint;
    if (httpStatus == 401 || httpStatus == 403)
        hint = QStringLiteral("  Check the key and its scopes in %1.").arg(Config::configPath());
    else if (httpStatus == 402)
        hint = QStringLiteral("  Your Runpod balance is too low.");
    else if (httpStatus == 400)
        hint = QStringLiteral("  Often means no capacity for that card right now — try another.");

    m_message->setText(QStringLiteral("Could not %1 (%2): %3%4")
                           .arg(what).arg(httpStatus).arg(message, hint));
    applyState();
}

void MainWindow::tickClock()
{
    double spent = 0;
    for (Slots::Id id : Slots::all()) {
        PodSlot *s = slot(id);
        s->tick();
        const PodInfo &p = s->pod();
        if (p.id.isEmpty() || !p.createdAt.isValid())
            continue;

        const qint64 secs = p.createdAt.secsTo(QDateTime::currentDateTimeUtc());
        const double cost = p.costPerHour * (double(secs) / 3600.0);
        spent += cost;

        if (m_cfg.warnAfterMinutes > 0
            && secs > qint64(m_cfg.warnAfterMinutes) * 60
            && !m_warnedPods.contains(p.id)) {
            m_warnedPods.insert(p.id);
            m_message->setText(QStringLiteral(
                "⚠  The %1 pod has been up %2 and has cost about $%3. "
                "Destroy it if you are done.")
                .arg(Slots::title(id), Ui::humanDuration(secs))
                .arg(cost, 0, 'f', 2));
        }
    }
    m_spent->setText(spent > 0 ? QStringLiteral("$%1 so far").arg(spent, 0, 'f', 2)
                               : QString());
}

void MainWindow::applyState()
{
    if (!m_cfg.isConfigured()) {
        m_total->setText(QStringLiteral("—"));
        m_message->setText(QStringLiteral("No API key. Press REFRESH to paste one in."));
        return;
    }

    // Computed from the pod list, not by adding up the cards. A pod the UI
    // failed to place still shows up in this number.
    const double rate = Slots::totalCost(m_pods);
    const int    n    = Slots::billingCount(m_pods);
    m_total->setText(QStringLiteral("$%1/hr").arg(rate, 0, 'f', 2));

    const QVector<PodInfo> loose = Slots::strays(m_pods, m_cfg.podPrefix);
    if (loose.isEmpty()) {
        m_stray->setVisible(false);
    } else {
        QStringList names;
        double extra = 0;
        for (const PodInfo &p : loose) {
            names << QStringLiteral("%1 ($%2/hr)").arg(p.name).arg(p.costPerHour, 0, 'f', 2);
            extra += p.costPerHour;
        }
        m_stray->setText(QStringLiteral(
            "⚠  %1 pod%2 billing that no card owns: %3. "
            "That is $%4/hr. Destroy %5 in the Runpod console.")
            .arg(loose.size()).arg(loose.size() == 1 ? QString() : QStringLiteral("s"),
                 names.join(QStringLiteral(", ")))
            .arg(extra, 0, 'f', 2)
            .arg(loose.size() == 1 ? QStringLiteral("it") : QStringLiteral("them")));
        m_stray->setVisible(true);
    }

    if (m_message->text().isEmpty() && m_haveFirstReply && n == 0)
        m_message->setText(QStringLiteral("Nothing running. Costing nothing."));

    writeBackendFile();
    tickClock();
}

void MainWindow::writeBackendFile()
{
    // Tells the ODROID-hosted coding tool which pod to talk to. Rewritten on
    // every poll: the tool re-reads it per request, so starting, destroying
    // or swapping a TEXT pod repoints the tool with nothing to restart. Only
    // active when the coding workflow is turned on (deployCoder).
    if (!m_cfg.deployCoder)
        return;
    const QString path = QDir::homePath()
        + QStringLiteral("/.config/qwen-coder-backend");
    QString url;
    if (PodSlot *s = slot(Slots::Id::Text)) {
        const PodInfo &p = s->pod();
        if (p.isRunning() && !p.endpointUrl().isEmpty())
            url = p.endpointUrl() + QStringLiteral("/v1");
    }
    QFile f(path);
    if (f.open(QIODevice::WriteOnly | QIODevice::Truncate | QIODevice::Text)) {
        f.write(url.toUtf8());   // empty when no TEXT pod is up
        f.close();
    }
}
QStringList MainWindow::buildArgs(const ModelChoice &m) const
{
    // -hf pulls the weights on the pod, straight from Hugging Face at
    // datacenter speed. Uploading from the camper over T-Mobile would take
    // hours for the same file.
    //
    // REPO AND FILE ARE SEPARATE FLAGS. The first build wrote
    // "-hf <repo>:<file.gguf>", reading the colon as a file selector. It is
    // not: llama.cpp treats whatever follows the colon as a QUANT TAG (Q4_K_M
    // and such) and looks for a file matching it. Handed a full filename it
    // resolves nothing, and llama-server exits at once -- which on Runpod
    // looks like a pod that is RUNNING and healthy while sitting at 0% GPU,
    // 0% CPU and 0% memory. --hf-file names the file outright and cannot be
    // misread. Diagnosed on the first live pod, 2026-12-04.
    //
    // --host 0.0.0.0 is required: bound to localhost the server is
    // unreachable through Runpod's port proxy, which looks exactly like a
    // model that failed to load.
    return QStringList{
        QStringLiteral("-hf"), m.hfRepo,
        QStringLiteral("--hf-file"), m.hfFile,
        QStringLiteral("-c"),  QString::number(m_cfg.contextSize),
        QStringLiteral("-ngl"), QStringLiteral("99"),
        QStringLiteral("--host"), QStringLiteral("0.0.0.0"),
        QStringLiteral("--port"), QStringLiteral("8080"),
    };
}

QStringList MainWindow::buildCoderEntrypoint(const ModelChoice &m) const
{
    // One shell script, run as the container entrypoint. It:
    //   1. starts llama-server in the background (model on :8080, --jinja on
    //      so tool-calling works),
    //   2. installs python + git, clones the Qwen Coder repo,
    //   3. runs the web tool in the foreground on coderPort, pointed at the
    //      local model. The foreground process is what keeps the container
    //      alive, so the tool staying up is what holds the pod up.
    //
    // The llama.cpp image's own entrypoint is the server binary; overriding
    // it means invoking that binary by path, which differs between image
    // revisions, so the script resolves it rather than hard-coding one.
    //
    // Everything is single-quoted into one /bin/sh -c string. The only values
    // interpolated are our own config, never user free-text, so there is no
    // shell-injection surface beyond what the operator already controls.
    const QString ctx = QString::number(m_cfg.contextSize);
    const QString port = QString::number(m_cfg.coderPort);
    // A blank token tells run.sh/server.py to mint a random one and print it
    // to the pod log; a set token is exported verbatim.
    const QString tokenLine = m_cfg.coderToken.isEmpty()
        ? QString()
        : QStringLiteral("export QWEN_TOKEN='%1'\n").arg(m_cfg.coderToken);

    const QString script = QStringLiteral(
        "set -e\n"
        "echo '[qwen-coder] resolving llama-server'\n"
        "LS=\"$(command -v llama-server 2>/dev/null)\"\n"
        "[ -z \"$LS\" ] && [ -x /app/llama-server ] && LS=/app/llama-server\n"
        "[ -z \"$LS\" ] && [ -x /llama-server ] && LS=/llama-server\n"
        "[ -z \"$LS\" ] && LS=llama-server\n"
        "echo \"[qwen-coder] starting model: $LS\"\n"
        "\"$LS\" -hf '%1' --hf-file '%2' -c %3 -ngl 99 "
        "--host 0.0.0.0 --port 8080 --jinja &\n"
        "echo '[qwen-coder] installing tool deps'\n"
        "export DEBIAN_FRONTEND=noninteractive\n"
        "apt-get update && apt-get install -y python3 python3-venv git curl\n"
        "git clone '%4' /opt/qwen-coder || (cd /opt/qwen-coder && git pull)\n"
        "cd /opt/qwen-coder\n"
        "export QWEN_BASE_URL='http://localhost:8080/v1'\n"
        "export QWEN_PORT='%5'\n"
        "%6"
        "echo '[qwen-coder] starting web tool on port %5'\n"
        "exec ./run.sh\n")
        .arg(m.hfRepo, m.hfFile, ctx, m_cfg.coderRepo, port, tokenLine);

    return { QStringLiteral("/bin/sh"), QStringLiteral("-c"), script };
}
