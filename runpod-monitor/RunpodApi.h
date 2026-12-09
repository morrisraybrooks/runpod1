#pragma once

// Thin client for the Runpod REST API v2 (https://api.runpod.io/v2).
//
// Auth is "Authorization: Bearer <key>". The key can spend money, so it is
// never logged, never put in a URL, and never included in the signals this
// class emits -- errors carry the HTTP status and Runpod's own message only.
//
// Only four calls matter for this app:
//   listPods()      GET    /v2/pods
//   createPod()     POST   /v2/pods
//   stopPod(id)     POST   /v2/pods/{id}/action  {"action":"stop"}
//   terminatePod()  DELETE /v2/pods/{id}
//
// STOP vs TERMINATE -- the money distinction this whole app exists to make
// obvious. stop leaves the pod's disk allocated and still billing. terminate
// destroys it and billing ends. The UI offers terminate as the normal
// "finished" action for exactly that reason; stop is not exposed at all in
// v1, but the call is kept here because a future "pause briefly" feature is
// the only honest use for it.

#include <QByteArray>
#include <QDateTime>
#include <QObject>
#include <QString>
#include <QVector>

class QNetworkAccessManager;
class QNetworkReply;

struct PodInfo {
    QString id;
    QString name;
    QString status;        // PROVISIONING, STARTING, RUNNING, EXITED, ERROR, TERMINATED
    QString gpuId;
    int     gpuCount = 1;
    QString dataCenterId;
    double  costPerHour = 0;
    QDateTime createdAt;   // UTC; invalid when Runpod did not supply it
    // Runpod does not return an ip/port mapping for HTTP ports. It returns
    // the ports as they were REQUESTED ("8080/http") and proxies them at a
    // predictable hostname instead. So the endpoint is derived, not read.
    int     httpPort = 0;  // the container port exposed over /http, if any

    // https://<id>-<port>.proxy.runpod.net -- empty until the pod has an id
    // and an http port. Reachable as soon as the pod runs, which is BEFORE
    // the model has downloaded, so a 404 here means "not ready", not "broken".
    QString endpointUrl() const {
        if (id.isEmpty() || httpPort <= 0)
            return QString();
        return QStringLiteral("https://%1-%2.proxy.runpod.net").arg(id).arg(httpPort);
    }

    bool isRunning() const { return status == QLatin1String("RUNNING"); }
    bool isBilling() const {
        // Anything that is not terminated is costing something: a pod that is
        // merely EXITED still holds its disk. Treated as billing so the UI
        // never shows "free" while Runpod is charging.
        return !status.isEmpty()
            && status != QLatin1String("TERMINATED");
    }
};

struct GpuTypeInfo {
    QString id;
    QString name;
    double  memoryGb = 0;
    double  communityPrice = 0;
    double  securePrice = 0;
};

class RunpodApi : public QObject {
    Q_OBJECT
public:
    explicit RunpodApi(QObject *parent = nullptr);

    void setApiKey(const QString &key) { m_apiKey = key; }
    bool hasApiKey() const { return !m_apiKey.isEmpty(); }

    // All four are fire-and-forget; the matching signal below carries the
    // result. Only one of each may be in flight -- a second call while one is
    // pending is dropped, which keeps a double-click from creating two pods.
    void listPods();
    void listGpuTypes();

    // image/args describe the container. The caller builds them because the
    // model choice lives in Config, not here.
    // entrypoint overrides the container image's own ENTRYPOINT. Pass it
    // empty for images whose entrypoint already starts the server (the
    // llama.cpp image does). It is REQUIRED for the stable-diffusion.cpp
    // image, whose entrypoint is the one-shot CLI: see ImagePod.h.
    //
    // The v2 schema types entrypoint and cmd as ARRAYS but args as a STRING,
    // so a shell script goes in as entrypoint ["/bin/sh","-c"] plus args
    // holding the whole script.
    void createPod(const QString &name,
                   const QString &gpuId,
                   int gpuCount,
                   const QString &image,
                   const QStringList &args,
                   int diskGb,
                   const QString &cloud,
                   const QStringList &ports,
                   const QStringList &entrypoint = {});

    void stopPod(const QString &podId);
    void terminatePod(const QString &podId);

signals:
    void podsReceived(const QVector<PodInfo> &pods);
    void gpuTypesReceived(const QVector<GpuTypeInfo> &types);
    void podCreated(const PodInfo &pod);
    void podTerminated(const QString &podId);
    void podStopped(const QString &podId);

    // message is safe to show: it is Runpod's text or a transport error,
    // never the request body and never the key.
    void failed(const QString &what, int httpStatus, const QString &message);

private:
    QNetworkReply *send(const QString &verb, const QString &path, const QByteArray &body);

    // Pulls Runpod's own error text out of a failed reply so the UI can show
    // the real reason (402 insufficient balance, 400 no capacity) instead of
    // a bare status code.
    static QString errorMessage(QNetworkReply *reply, const QByteArray &body);

    static PodInfo parsePod(const class QJsonObject &o);

    QNetworkAccessManager *m_net;
    QString m_apiKey;

    // Guards against overlapping requests of the same kind. Create is the one
    // that costs money if it doubles up, hence the explicit flag rather than
    // relying on the UI disabling a button.
    bool m_listInFlight     = false;
    bool m_createInFlight   = false;
    bool m_gpuListInFlight  = false;
};
