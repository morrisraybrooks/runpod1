#include "RunpodApi.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QUrl>

namespace {
const char *const kBase = "https://api.runpod.io/v2";

// Runpod returns its own JSON error body on 4xx. The shape varies between
// {"error":"..."} and {"message":"..."}, so both are tried before falling
// back to the transport-level string.
QString jsonError(const QByteArray &body)
{
    const QJsonDocument d = QJsonDocument::fromJson(body);
    if (!d.isObject())
        return QString();
    const QJsonObject o = d.object();

    QString head;
    for (const char *k : {"error", "message", "detail"}) {
        const QJsonValue v = o.value(QLatin1String(k));
        if (v.isString() && !v.toString().isEmpty()) { head = v.toString(); break; }
    }

    // A 422 says only "Request validation failed" at the top level; the field
    // that actually failed is in "errors". Without this the message tells you
    // nothing you can act on.
    QStringList detail;
    for (const QJsonValue &v : o.value(QStringLiteral("errors")).toArray())
        if (v.isString())
            detail << v.toString();

    if (!detail.isEmpty())
        return head.isEmpty() ? detail.join(QStringLiteral("; "))
                              : head + QStringLiteral(" -- ") + detail.join(QStringLiteral("; "));
    return head;
}
} // namespace

RunpodApi::RunpodApi(QObject *parent)
    : QObject(parent), m_net(new QNetworkAccessManager(this))
{
}

QNetworkReply *RunpodApi::send(const QString &verb, const QString &path, const QByteArray &body)
{
    QNetworkRequest req{QUrl(QLatin1String(kBase) + path)};
    req.setRawHeader("Authorization", "Bearer " + m_apiKey.toUtf8());
    req.setRawHeader("Accept", "application/json");
    if (!body.isEmpty())
        req.setHeader(QNetworkRequest::ContentTypeHeader, QStringLiteral("application/json"));

    if (verb == QLatin1String("GET"))
        return m_net->get(req);
    if (verb == QLatin1String("POST"))
        return m_net->post(req, body);
    if (verb == QLatin1String("DELETE"))
        return m_net->deleteResource(req);
    return nullptr;
}

QString RunpodApi::errorMessage(QNetworkReply *reply, const QByteArray &body)
{
    const QString fromJson = jsonError(body);
    if (!fromJson.isEmpty())
        return fromJson;
    return reply->errorString();
}

PodInfo RunpodApi::parsePod(const QJsonObject &o)
{
    PodInfo p;
    p.id     = o.value(QStringLiteral("id")).toString();
    p.name   = o.value(QStringLiteral("name")).toString();
    p.status = o.value(QStringLiteral("status")).toString();
    p.costPerHour  = o.value(QStringLiteral("cost")).toDouble();
    p.dataCenterId = o.value(QStringLiteral("dataCenterId")).toString();

    const QJsonObject gpu = o.value(QStringLiteral("gpu")).toObject();
    p.gpuId = gpu.value(QStringLiteral("id")).toString();
    p.gpuCount = gpu.value(QStringLiteral("count")).toInt(1);

    // startedAt is when billing actually began; createdAt covers the queue
    // time before that. Prefer startedAt so the runtime clock matches the
    // bill, and fall back only when it is absent.
    const QString started = o.value(QStringLiteral("startedAt")).toString();
    const QString created = o.value(QStringLiteral("createdAt")).toString();
    p.createdAt = QDateTime::fromString(started.isEmpty() ? created : started, Qt::ISODate);
    if (p.createdAt.isValid())
        p.createdAt.setTimeSpec(Qt::UTC);

    // Ports come back as the strings they were requested with, e.g.
    // ["8080/http"] -- NOT as objects carrying an ip and a mapped port. An
    // earlier build looked for privatePort/publicPort objects, found none,
    // and so never showed an endpoint for a pod that was serving fine.
    // A text pod with the coding tool exposes TWO http ports (8080 model,
    // 8000 UI). The endpoint the app probes and shows is the MODEL, so 8080
    // wins when present; otherwise the first http port is used, which keeps
    // single-port pods (image pods, model-only pods) behaving as before.
    int firstHttp = 0;
    for (const QJsonValue &v : o.value(QStringLiteral("ports")).toArray()) {
        const QString spec = v.toString();
        if (!spec.endsWith(QLatin1String("/http")))
            continue;
        const int port = spec.left(spec.indexOf(QLatin1Char('/'))).toInt();
        if (port <= 0)
            continue;
        if (port == 8080) { p.httpPort = 8080; break; }
        if (firstHttp == 0) firstHttp = port;
    }
    if (p.httpPort == 0)
        p.httpPort = firstHttp;
    return p;
}

void RunpodApi::listPods()
{
    if (m_listInFlight || !hasApiKey())
        return;
    m_listInFlight = true;

    QNetworkReply *reply = send(QStringLiteral("GET"), QStringLiteral("/pods"), {});
    if (!reply) { m_listInFlight = false; return; }

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        m_listInFlight = false;

        const QByteArray body = reply->readAll();
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error() != QNetworkReply::NoError) {
            emit failed(QStringLiteral("list pods"), status, errorMessage(reply, body));
            return;
        }

        QVector<PodInfo> pods;
        const QJsonObject root = QJsonDocument::fromJson(body).object();
        const QJsonArray arr = root.value(QStringLiteral("pods")).toArray();
        for (const QJsonValue &v : arr)
            pods.append(parsePod(v.toObject()));
        emit podsReceived(pods);
    });
}

void RunpodApi::listGpuTypes()
{
    if (m_gpuListInFlight || !hasApiKey())
        return;
    m_gpuListInFlight = true;

    QNetworkReply *reply = send(QStringLiteral("GET"), QStringLiteral("/catalog/gpus"), {});
    if (!reply) { m_gpuListInFlight = false; return; }

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        m_gpuListInFlight = false;

        const QByteArray body = reply->readAll();
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error() != QNetworkReply::NoError) {
            emit failed(QStringLiteral("list GPU types"), status, errorMessage(reply, body));
            return;
        }

        // The catalog has been served both as a bare array and wrapped in an
        // object during the v2 rollout. Accept either rather than break on a
        // shape change that does not affect the fields we read.
        const QJsonDocument d = QJsonDocument::fromJson(body);
        QJsonArray arr = d.isArray() ? d.array()
                                     : d.object().value(QStringLiteral("gpus")).toArray();

        QVector<GpuTypeInfo> out;
        for (const QJsonValue &v : arr) {
            const QJsonObject o = v.toObject();
            GpuTypeInfo g;
            g.id       = o.value(QStringLiteral("id")).toString();
            g.name     = o.value(QStringLiteral("name")).toString();
            g.memoryGb = o.value(QStringLiteral("memory")).toDouble();
            const QJsonObject price = o.value(QStringLiteral("price")).toObject();
            g.communityPrice = price.value(QStringLiteral("community")).toDouble();
            g.securePrice    = price.value(QStringLiteral("secure")).toDouble();
            if (!g.id.isEmpty())
                out.append(g);
        }
        emit gpuTypesReceived(out);
    });
}

void RunpodApi::createPod(const QString &name,
                          const QString &gpuId,
                          int gpuCount,
                          const QString &image,
                          const QStringList &args,
                          int diskGb,
                          const QString &cloud,
                          const QStringList &ports,
                          const QStringList &entrypoint)
{
    if (m_createInFlight || !hasApiKey())
        return;
    m_createInFlight = true;

    // Container fields sit at the TOP level of CreatePodRequest, not nested
    // under a "container" object -- the v2 schema folds ContainerConfig in
    // via allOf. Nesting them is accepted by the parser and then silently
    // ignored, which looks like "the pod started but ran the wrong command".
    QJsonObject gpu;
    gpu.insert(QStringLiteral("id"), gpuId);
    gpu.insert(QStringLiteral("count"), gpuCount < 1 ? 1 : gpuCount);

    // ONE STRING, not an array. The v2 schema rejects an array outright with
    // "$.args: got array, want string" -- a 422 that the generic message
    // ("Request validation failed") does not explain. Verified against the
    // live API on 2026-12-04.
    const QString argLine = args.join(QLatin1Char(' '));

    QJsonArray portArr;
    for (const QString &p : ports)
        portArr.append(p);

    QJsonObject body;
    body.insert(QStringLiteral("name"), name);
    body.insert(QStringLiteral("image"), image);
    body.insert(QStringLiteral("gpu"), gpu);
    body.insert(QStringLiteral("disk"), diskGb);
    body.insert(QStringLiteral("cloud"), cloud);
    body.insert(QStringLiteral("ports"), portArr);
    // args and entrypoint are MUTUALLY EXCLUSIVE. The API answers a body
    // carrying both with:
    //   400 "`args` conflicts with `entrypoint`/`cmd`; they encode the same
    //        field and must describe the same command"
    // entrypoint wins here, because a caller that supplied one meant to
    // replace the image's command outright. Dropping args silently would
    // hide a caller bug, so it is reported instead.
    if (!entrypoint.isEmpty() && !argLine.isEmpty()) {
        m_createInFlight = false;
        emit failed(QStringLiteral("create pod"), 0,
                    QStringLiteral("internal: args and entrypoint cannot both be set"));
        return;
    }

    if (!argLine.isEmpty())
        body.insert(QStringLiteral("args"), argLine);

    // entrypoint is an ARRAY in the v2 schema, unlike args. Omitted entirely
    // when empty so the image's own entrypoint is left alone -- sending an
    // empty array would override it with nothing and the pod would start no
    // process at all.
    if (!entrypoint.isEmpty()) {
        QJsonArray epArr;
        for (const QString &e : entrypoint)
            epArr.append(e);
        body.insert(QStringLiteral("entrypoint"), epArr);
    }

    QNetworkReply *reply = send(QStringLiteral("POST"), QStringLiteral("/pods"),
                                QJsonDocument(body).toJson(QJsonDocument::Compact));
    if (!reply) { m_createInFlight = false; return; }

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        reply->deleteLater();
        m_createInFlight = false;

        const QByteArray respBody = reply->readAll();
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error() != QNetworkReply::NoError) {
            emit failed(QStringLiteral("create pod"), status, errorMessage(reply, respBody));
            return;
        }
        emit podCreated(parsePod(QJsonDocument::fromJson(respBody).object()));
    });
}

void RunpodApi::stopPod(const QString &podId)
{
    if (!hasApiKey() || podId.isEmpty())
        return;

    QJsonObject body;
    body.insert(QStringLiteral("action"), QStringLiteral("stop"));

    QNetworkReply *reply = send(QStringLiteral("POST"),
                                QStringLiteral("/pods/") + podId + QStringLiteral("/action"),
                                QJsonDocument(body).toJson(QJsonDocument::Compact));
    if (!reply)
        return;

    connect(reply, &QNetworkReply::finished, this, [this, reply, podId]() {
        reply->deleteLater();
        const QByteArray body = reply->readAll();
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error() != QNetworkReply::NoError) {
            emit failed(QStringLiteral("stop pod"), status, errorMessage(reply, body));
            return;
        }
        emit podStopped(podId);
    });
}

void RunpodApi::terminatePod(const QString &podId)
{
    if (!hasApiKey() || podId.isEmpty())
        return;

    QNetworkReply *reply = send(QStringLiteral("DELETE"),
                                QStringLiteral("/pods/") + podId, {});
    if (!reply)
        return;

    connect(reply, &QNetworkReply::finished, this, [this, reply, podId]() {
        reply->deleteLater();
        const QByteArray body = reply->readAll();
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();

        // 404 means it is already gone. That is the outcome the user asked
        // for, so it is reported as success rather than as an error they
        // would have to interpret.
        if (reply->error() != QNetworkReply::NoError && status != 404) {
            emit failed(QStringLiteral("destroy pod"), status, errorMessage(reply, body));
            return;
        }
        emit podTerminated(podId);
    });
}
