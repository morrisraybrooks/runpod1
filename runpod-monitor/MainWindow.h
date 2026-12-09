#pragma once

// The window. Three pod slots, one shared API client, one poll timer.
//
// The single-pod version of this app adopted the first billing pod it found
// and ignored the rest, so a second pod could charge $0.59/hr with nothing on
// screen to show it. Every readout here is therefore derived from the FULL
// pod list: the header total counts every billing pod, and any pod that
// belongs to no slot is reported as a stray rather than dropped.

#include <QMainWindow>
#include <QMap>
#include <QSet>

#include "Config.h"
#include "ImagePod.h"
#include "PodSlot.h"
#include "RunpodApi.h"
#include "Slots.h"

class QLabel;
class QPushButton;
class QTimer;

class MainWindow : public QMainWindow {
    Q_OBJECT
public:
    explicit MainWindow(QWidget *parent = nullptr);

private slots:
    void onStartRequested(Slots::Id id);
    void onDestroyRequested(Slots::Id id);
    void onRefreshClicked();

    void onPodsReceived(const QVector<PodInfo> &pods);
    void onGpuTypesReceived(const QVector<GpuTypeInfo> &types);
    void onPodCreated(const PodInfo &pod);
    void onPodTerminated(const QString &podId);
    void onApiFailed(const QString &what, int httpStatus, const QString &message);

    // Drives the runtime and cost readouts every second off a local clock,
    // rather than re-polling Runpod, so the numbers move smoothly without a
    // request per tick.
    void tickClock();

    // Polls Runpod for real. Slow when idle, brisk while a pod is coming up.
    void poll();

private:
    void buildUi();
    void applyState();
    void writeBackendFile();
    void askForApiKey();

    QStringList buildArgs(const ModelChoice &m) const;

    // Entrypoint for a TEXT pod that runs llama-server AND the Qwen Coder web
    // tool. Used instead of buildArgs when Config::deployCoder is set.
    QStringList buildCoderEntrypoint(const ModelChoice &m) const;
    ImagePodSpec imageSpec(const ModelChoice &m) const;

    PodSlot *slot(Slots::Id id) const { return m_slots.value(id); }

    Config     m_cfg;
    RunpodApi *m_api = nullptr;

    // QMap, not QHash: an enum class has operator< already, while QHash
// would need a qHash overload for no benefit at three entries.
QMap<Slots::Id, PodSlot *> m_slots;

    // The last full pod list. Kept because the header total and the stray
    // warning are computed from it, never from what the cards are showing.
    QVector<PodInfo> m_pods;
    bool m_haveFirstReply = false;

    // Which slot a create is for. The API reply does not say, so it is
    // remembered between the request and podCreated.
    Slots::Id m_pendingSlot = Slots::Id::Text;
    bool      m_createInFlight = false;

    QTimer *m_clock = nullptr;
    QTimer *m_poll  = nullptr;

    QLabel *m_total   = nullptr;   // $/hr across every billing pod
    QLabel *m_spent   = nullptr;   // $ so far this session
    QLabel *m_stray   = nullptr;   // pods belonging to no slot
    QLabel *m_message = nullptr;

    QPushButton *m_refreshBtn = nullptr;

    // Slots already nagged about their age, so the warning fires once per
    // pod rather than every second.
    QSet<QString> m_warnedPods;
};
