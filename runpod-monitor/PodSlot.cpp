#include "PodSlot.h"

#include <QComboBox>
#include <QDateTime>
#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QVBoxLayout>

#include "Ui.h"

PodSlot::PodSlot(Slots::Id id, const Config &cfg, QWidget *parent)
    : QWidget(parent), m_id(id), m_cfg(cfg)
{
    buildUi();
    applyState();
}

void PodSlot::buildUi()
{
    auto *outer = new QVBoxLayout(this);
    outer->setContentsMargins(0, 0, 0, 0);

    auto *well = Ui::makeWell();
    outer->addWidget(well);

    auto *v = new QVBoxLayout(well);
    v->setContentsMargins(16, 9, 16, 9);
    v->setSpacing(5);

    // --- title row: dot, name, uptime -------------------------------------
    auto *top = new QHBoxLayout;
    top->setSpacing(10);
    m_dot    = Ui::makeLabel(QStringLiteral("●"), Theme::h1, Theme::stateStopped);
    m_title  = Ui::makeLabel(Slots::title(m_id), Theme::h1, Theme::textPrimary, true);
    m_uptime = Ui::makeLabel(QString(), Theme::body, Theme::textSecondary);
    top->addWidget(m_dot);
    top->addWidget(m_title);
    top->addStretch();
    top->addWidget(m_uptime);
    v->addLayout(top);

    // What it is running, and what that costs. One line, because a card that
    // is not running should stay short enough that three of them fit.
    auto *info = new QHBoxLayout;
    info->setSpacing(10);
    m_detail = Ui::makeLabel(QString(), Theme::body, Theme::textSecondary);
    m_detail->setWordWrap(false);
    m_rate   = Ui::makeLabel(QString(), Theme::body, Theme::textSecondary);
    info->addWidget(m_detail, 1);
    info->addWidget(m_rate);
    v->addLayout(info);

    QFont comboFont(QLatin1String(Theme::fontFamily));
    comboFont.setPixelSize(Theme::body);

    auto addCombo = [&](const QString &) {
        auto *b = new QComboBox;
        b->setFont(comboFont);
        b->setStyleSheet(Ui::comboStyle());
        v->addWidget(b);
        return b;
    };

    // Only the spare slot asks what kind of pod it is. The other two are
    // fixed, which removes the mistake that cost a pod earlier: starting a
    // text pod while meaning to make pictures.
    if (m_id == Slots::Id::Other) {
        m_kindBox = addCombo(QStringLiteral("MAKE"));
        m_kindBox->addItem(QStringLiteral("Text  -  chat and writing"));
        m_kindBox->addItem(QStringLiteral("Pictures  -  image generation"));
        connect(m_kindBox, QOverload<int>::of(&QComboBox::currentIndexChanged),
                this, &PodSlot::onKindChanged);
    }

    m_modelBox = addCombo(QStringLiteral("MODEL"));
    m_gpuBox   = addCombo(QStringLiteral("GPU"));

    onKindChanged();   // fills MODEL for whatever kind this slot is

    for (const GpuChoice &g : m_cfg.gpus)
        m_gpuBox->addItem(QStringLiteral("%1   $%2/hr")
                              .arg(g.label).arg(g.pricePerHour, 0, 'f', 2));
    if (m_cfg.gpus.isEmpty())
        m_gpuBox->addItem(QStringLiteral("No GPUs in config file"));

    m_endpoint = Ui::makeLabel(QString(), Theme::body, Theme::interactive);
    // A real link: one click opens the browser. It stays selectable too, so
    // the URL can still be copied for a terminal.
    m_endpoint->setOpenExternalLinks(true);
    m_endpoint->setTextInteractionFlags(Qt::TextBrowserInteraction);
    m_endpoint->setCursor(Qt::PointingHandCursor);
    m_endpoint->setToolTip(QStringLiteral("Click to open in your browser"));
    m_endpoint->setVisible(false);
    v->addWidget(m_endpoint);

    // Second link, only ever used by the Text slot: the Qwen Coder web tool
    // that rides along on the pod when Config::deployCoder is set. Built like
    // the endpoint so one click opens it and the URL stays copyable.
    m_coderLink = Ui::makeLabel(QString(), Theme::body, Theme::interactive);
    m_coderLink->setOpenExternalLinks(true);
    m_coderLink->setTextInteractionFlags(Qt::TextBrowserInteraction);
    m_coderLink->setCursor(Qt::PointingHandCursor);
    m_coderLink->setToolTip(QStringLiteral(
        "Click to open the Qwen Coder web tool running on this pod."));
    m_coderLink->setVisible(false);
    v->addWidget(m_coderLink);

    // --- buttons -----------------------------------------------------------
    QFont btnFont(QLatin1String(Theme::fontFamily));
    btnFont.setPixelSize(Theme::body);

    auto *row = new QHBoxLayout;
    row->setSpacing(10);

    m_startBtn = new QPushButton(QStringLiteral("START"));
    m_startBtn->setFont(btnFont);
    m_startBtn->setStyleSheet(Ui::buttonStyle(Theme::stateRunning, true));
    m_startBtn->setCursor(Qt::PointingHandCursor);
    connect(m_startBtn, &QPushButton::clicked,
            this, [this] { emit startRequested(m_id); });

    // Neutral, not alarm red: destroying is what STOPS the meter, and making
    // it look dangerous would train the wrong reflex.
    m_destroyBtn = new QPushButton(QStringLiteral("DESTROY"));
    m_destroyBtn->setFont(btnFont);
    m_destroyBtn->setStyleSheet(Ui::buttonStyle(Theme::stateWarn, true));
    m_destroyBtn->setCursor(Qt::PointingHandCursor);
    connect(m_destroyBtn, &QPushButton::clicked,
            this, [this] { emit destroyRequested(m_id); });

    row->addWidget(m_startBtn);
    row->addWidget(m_destroyBtn);
    v->addLayout(row);
}

void PodSlot::onKindChanged()
{
    if (!m_modelBox)
        return;
    m_modelBox->clear();
    const QVector<ModelChoice> &list =
        (kind() == Kind::Image) ? m_cfg.imageModels : m_cfg.models;
    for (const ModelChoice &m : list)
        m_modelBox->addItem(QStringLiteral("%1  (~%2 GB download)")
                                .arg(m.label).arg(m.sizeGb, 0, 'f', 0));
    if (list.isEmpty())
        m_modelBox->addItem(QStringLiteral("No models in config file"));
}

PodSlot::Kind PodSlot::kind() const
{
    switch (m_id) {
    case Slots::Id::Text:  return Kind::Llm;
    case Slots::Id::Image: return Kind::Image;
    case Slots::Id::Other: break;
    }
    return (m_kindBox && m_kindBox->currentIndex() == 1) ? Kind::Image : Kind::Llm;
}

ModelChoice PodSlot::currentModel() const
{
    const QVector<ModelChoice> &list =
        (kind() == Kind::Image) ? m_cfg.imageModels : m_cfg.models;
    const int i = m_modelBox ? m_modelBox->currentIndex() : -1;
    if (i < 0 || i >= list.size())
        return ModelChoice{};
    return list.at(i);
}

GpuChoice PodSlot::currentGpu() const
{
    const int i = m_gpuBox ? m_gpuBox->currentIndex() : -1;
    if (i < 0 || i >= m_cfg.gpus.size())
        return GpuChoice{};
    return m_cfg.gpus.at(i);
}

void PodSlot::setPod(const PodInfo &p)
{
    m_pod = p;
    applyState();
}

void PodSlot::setBusy(bool busy)
{
    m_busy = busy;
    applyState();
}

void PodSlot::tick()
{
    if (m_pod.id.isEmpty())
        return;
    applyState();
}

void PodSlot::applyState()
{
    const bool has = !m_pod.id.isEmpty();

    // The dot is the one thing readable from across the room, so it carries
    // the state that matters: is this costing money right now.
    QColor dot = Theme::stateStopped;
    if (has && m_pod.isRunning())      dot = Theme::stateRunning;
    else if (has)                      dot = Theme::stateWarn;
    m_dot->setStyleSheet(QStringLiteral("color:%1; background:transparent; border:none;")
                             .arg(dot.name()));

    if (has) {
        QString up;
        if (m_pod.createdAt.isValid()) {
            const qint64 secs = m_pod.createdAt.secsTo(QDateTime::currentDateTimeUtc());
            up = QStringLiteral("up %1").arg(Ui::humanDuration(secs));
        }
        m_uptime->setText(up);
        m_detail->setText(m_pod.isRunning() ? QStringLiteral("Running")
                                            : m_pod.status.toLower());
        m_rate->setText(QStringLiteral("$%1/hr").arg(m_pod.costPerHour, 0, 'f', 2));

        // The link goes to the ROOT, never to /v1.
        //
        // /v1 is an API prefix, not a page: a browser opening it gets
        // {"error":"File Not Found"} and the pod looks broken. llama-server
        // serves a working chat page at the root, so clicking the link lands
        // somewhere useful. The /v1 address is still what the camper brain
        // and coding tools need, which is what the tooltip says.
        const QString url = m_pod.endpointUrl();
        // Underlined and in the link colour, so it reads as something to
        // click rather than as another line of status text.
        m_endpoint->setText(url.isEmpty() ? QString()
            : QStringLiteral("<a href=\"%1\" style=\"color:%2;\">%1</a>")
                  .arg(url, Theme::interactive.name()));
        m_endpoint->setToolTip(
            m_pod.httpPort == 8080
                ? QStringLiteral("Click to open the chat page.\n"
                                 "For the camper brain or a coding tool, use\n%1/v1")
                      .arg(url)
                : QStringLiteral("Click to open it.\n"
                                 "This is the address sd-remote points your\n"
                                 "picture page at."));
        m_endpoint->setVisible(!url.isEmpty());

        // Coding-tool link: shown only when the app baked the tool into this
        // pod (deployCoder) and only on the Text slot. Derived from the pod
        // id exactly like the model endpoint, so a brand-new pod needs
        // nothing typed -- start it, it goes green, click this.
        QString coderUrl;
        if (m_cfg.deployCoder && m_id == Slots::Id::Text && !m_pod.id.isEmpty())
            coderUrl = QStringLiteral("http://localhost:%1").arg(m_cfg.coderPort);
        m_coderLink->setText(coderUrl.isEmpty() ? QString()
            : QStringLiteral("Coding tool: <a href=\"%1\" style=\"color:%2;\">%1</a>")
                  .arg(coderUrl, Theme::interactive.name()));
        m_coderLink->setVisible(!coderUrl.isEmpty());
    } else {
        m_uptime->setText(QString());
        m_detail->setText(QStringLiteral("not running"));
        m_rate->setText(QString());
        m_endpoint->setVisible(false);
        m_coderLink->setVisible(false);
    }

    // Exactly one of the two is ever available: a slot holds one pod, so
    // START with a pod present would rent a second one for the same card.
    m_startBtn->setEnabled(!has && !m_busy);
    m_destroyBtn->setEnabled(has && !m_busy);

    // The pickers are what the NEXT pod will be, so they are meaningless
    // while this slot already holds one.
    if (m_modelBox) m_modelBox->setEnabled(!has);
    if (m_gpuBox)   m_gpuBox->setEnabled(!has);
    if (m_kindBox)  m_kindBox->setEnabled(!has);
}
