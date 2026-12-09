#pragma once

// One pod slot: a card with its own status, model, GPU and buttons.
//
// The card is deliberately dumb. It shows what it is told and emits what was
// clicked; MainWindow owns the API and decides what a start actually rents.
// Keeping it that way means three cards cannot each hold a half-copy of the
// create logic and drift apart.
//
// A slot shows at most one pod. Which pod is decided by name (see Slots.h),
// not by anything held in memory, so closing and reopening the app puts every
// running pod back on the card it was started from.

#include <QWidget>

#include "Config.h"
#include "RunpodApi.h"
#include "Slots.h"

class QComboBox;
class QLabel;
class QPushButton;

class PodSlot : public QWidget {
    Q_OBJECT
public:
    PodSlot(Slots::Id id, const Config &cfg, QWidget *parent = nullptr);

    Slots::Id id() const { return m_id; }

    // The pod this card is showing, or an empty PodInfo for none.
    const PodInfo &pod() const { return m_pod; }
    void setPod(const PodInfo &p);

    // Re-renders the runtime and cost readouts. Driven from one timer in
    // MainWindow rather than a timer per card.
    void tick();

    ModelChoice currentModel() const;
    GpuChoice   currentGpu() const;

    // Text slot -> always Llm, Pictures -> always Image. The spare slot lets
    // the user choose, which is the only reason the picker exists at all.
    enum class Kind { Llm, Image };
    Kind kind() const;

    // Disabled while a create or destroy is in flight anywhere, so a second
    // click cannot rent a second pod.
    void setBusy(bool busy);

signals:
    void startRequested(Slots::Id id);
    void destroyRequested(Slots::Id id);

private slots:
    void onKindChanged();

private:
    void buildUi();
    void applyState();

    Slots::Id m_id;
    const Config &m_cfg;
    PodInfo m_pod;
    bool m_busy = false;

    QLabel *m_dot      = nullptr;
    QLabel *m_title    = nullptr;
    QLabel *m_uptime   = nullptr;
    QLabel *m_detail   = nullptr;
    QLabel *m_rate     = nullptr;
    QLabel *m_endpoint = nullptr;
    QLabel *m_coderLink = nullptr;   // Text slot, when deployCoder is on

    QComboBox *m_kindBox  = nullptr;   // only built for the spare slot
    QComboBox *m_modelBox = nullptr;
    QComboBox *m_gpuBox   = nullptr;

    QPushButton *m_startBtn   = nullptr;
    QPushButton *m_destroyBtn = nullptr;
};
