#pragma once

// Three independent pod slots: one for text, one for pictures, one spare.
//
// The hard requirement is that a pod can NEVER become invisible. The old
// single-pod app took the first billing pod it found and ignored the rest,
// so a second pod kept charging with nothing on screen showing it. Slots fix
// that only if every running pod is accounted for, which is why this header
// also defines what a "stray" is -- a billing pod that belongs to no slot --
// rather than quietly dropping it.
//
// Ownership is carried in the pod's NAME, because that is the only thing
// that survives the app being closed and reopened. Runpod has no notion of
// our slots, so a pod started yesterday has to be re-identified from its
// name alone on the next launch.

#include <QDateTime>
#include <QString>
#include <QVector>

#include "RunpodApi.h"

namespace Slots {

enum class Id { Text, Image, Other };

inline QVector<Id> all() { return { Id::Text, Id::Image, Id::Other }; }

// The tag that goes in the pod name. Short, lowercase, and fixed forever:
// changing one orphans every pod already running under the old spelling.
inline QString tag(Id id)
{
    switch (id) {
    case Id::Text:  return QStringLiteral("text");
    case Id::Image: return QStringLiteral("img");
    case Id::Other: return QStringLiteral("other");
    }
    return QString();
}

inline QString title(Id id)
{
    switch (id) {
    case Id::Text:  return QStringLiteral("TEXT");
    case Id::Image: return QStringLiteral("PICTURES");
    case Id::Other: return QStringLiteral("OTHER");
    }
    return QString();
}

// <prefix>-<tag>-<MMDD-HHMM>, e.g. runpod-img-1204-2155.
inline QString podName(const QString &prefix, Id id, const QDateTime &when)
{
    return QStringLiteral("%1-%2-%3")
        .arg(prefix, tag(id), when.toString(QStringLiteral("MMdd-hhmm")));
}

// Does this pod belong to this slot?
//
// The separators matter. Matching on "runpod-img" alone would also claim a
// pod called "runpod-imgtest", and matching without the trailing dash would
// make the Other slot claim anything starting "runpod-other...". Both ends
// are anchored so each pod belongs to at most one slot.
inline bool belongsTo(const QString &podName, const QString &prefix, Id id)
{
    return podName.startsWith(prefix + QLatin1Char('-') + tag(id)
                              + QLatin1Char('-'));
}

// Every billing pod that no slot claims.
//
// Pods made by the single-pod version of this app land here: they are named
// <prefix>-<date> with no tag. That is deliberate. They are still costing
// money, so they get shown and counted rather than adopted into a slot they
// were never started from.
inline QVector<PodInfo> strays(const QVector<PodInfo> &pods,
                               const QString &prefix)
{
    QVector<PodInfo> out;
    for (const PodInfo &p : pods) {
        if (!p.isBilling())
            continue;
        bool owned = false;
        for (Id id : all())
            if (belongsTo(p.name, prefix, id)) { owned = true; break; }
        if (!owned)
            out.append(p);
    }
    return out;
}

// What Runpod is charging in total, across every billing pod -- slots and
// strays alike. This is the number the window header shows, and it is
// computed from the pod list rather than by adding up the slots, so a pod
// the UI has not placed can never be left out of it.
inline double totalCost(const QVector<PodInfo> &pods)
{
    double sum = 0;
    for (const PodInfo &p : pods)
        if (p.isBilling())
            sum += p.costPerHour;
    return sum;
}

inline int billingCount(const QVector<PodInfo> &pods)
{
    int n = 0;
    for (const PodInfo &p : pods)
        if (p.isBilling())
            ++n;
    return n;
}

} // namespace Slots
