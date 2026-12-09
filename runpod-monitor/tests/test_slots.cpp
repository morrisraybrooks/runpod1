// Tests for pod-to-slot ownership and the total cost.
//
// This is the money-critical part of the multi-slot change. The bug being
// prevented is specific and has already happened once: the single-pod app
// adopted the first billing pod and silently ignored every other one, so a
// forgotten pod charged $0.59/hr with nothing on screen to show it.

#include <QtTest>

#include "Slots.h"

using namespace Slots;

static PodInfo pod(const QString &name, const QString &status = "RUNNING",
                   double cost = 0.59)
{
    PodInfo p;
    p.id = name;              // id value is irrelevant here, only uniqueness
    p.name = name;
    p.status = status;
    p.costPerHour = cost;
    return p;
}

class TestSlots : public QObject {
    Q_OBJECT
private slots:
    void nameCarriesTheSlotSoItSurvivesARestart();
    void eachPodBelongsToAtMostOneSlot();
    void oldSinglePodNamesAreStraysNotAdoptions();
    void totalCostCountsEveryBillingPodIncludingStrays();
    void terminatedPodsAreFreeAndNotStrays();
    void exitedPodStillCountsBecauseItStillCharges();
};

void TestSlots::nameCarriesTheSlotSoItSurvivesARestart()
{
    // Runpod knows nothing about slots, so the name is the ONLY record of
    // which card a pod belongs to once the app is closed.
    const QDateTime t(QDate(2026, 12, 4), QTime(21, 55));
    QCOMPARE(podName("runpod", Id::Image, t),
             QStringLiteral("runpod-img-1204-2155"));

    QVERIFY(belongsTo("runpod-img-1204-2155", "runpod", Id::Image));
    QVERIFY(!belongsTo("runpod-img-1204-2155", "runpod", Id::Text));
}

void TestSlots::eachPodBelongsToAtMostOneSlot()
{
    // Both separators are load-bearing. Without the trailing dash,
    // "runpod-imgtest-..." would be claimed by the picture slot; without the
    // leading one, a prefix change could make two slots claim one pod, and
    // then two cards would offer to destroy the same thing.
    QVERIFY(!belongsTo("runpod-imgtest-1204-2155", "runpod", Id::Image));
    QVERIFY(!belongsTo("runpod-otherthing-1204", "runpod", Id::Other));

    const QVector<PodInfo> ps = { pod("runpod-text-1204-2155"),
                                  pod("runpod-img-1204-2156"),
                                  pod("runpod-other-1204-2157") };
    for (const PodInfo &p : ps) {
        int owners = 0;
        for (Id id : all())
            if (belongsTo(p.name, "runpod", id)) ++owners;
        QCOMPARE(owners, 1);
    }
}

void TestSlots::oldSinglePodNamesAreStraysNotAdoptions()
{
    // Pods from the single-pod version are named <prefix>-<date>, with no
    // tag. Adopting one into a slot would attach a card's DESTROY button to
    // a pod the user started under different rules; leaving it out entirely
    // would hide a real charge. It is shown as a stray instead.
    const QVector<PodInfo> ps = { pod("runpod-1204-1947"),
                                  pod("runpod-img-1204-2155") };
    const QVector<PodInfo> s = strays(ps, "runpod");
    QCOMPARE(s.size(), 1);
    QCOMPARE(s.at(0).name, QStringLiteral("runpod-1204-1947"));
}

void TestSlots::totalCostCountsEveryBillingPodIncludingStrays()
{
    // THE regression test. The header total is computed from the pod list,
    // never by adding up what the three cards happen to be showing, so a pod
    // the UI failed to place still appears in the money.
    const QVector<PodInfo> ps = { pod("runpod-text-1204-2155", "RUNNING", 0.59),
                                  pod("runpod-img-1204-2156",  "RUNNING", 0.59),
                                  pod("somebody-elses-pod",    "RUNNING", 1.20) };
    QVERIFY(qAbs(totalCost(ps) - 2.38) < 0.0001);
    QCOMPARE(billingCount(ps), 3);
}

void TestSlots::terminatedPodsAreFreeAndNotStrays()
{
    // A terminated pod lingers in the API listing. Counting it would show a
    // cost for something already dead, and the user would hunt for a pod
    // that does not exist.
    const QVector<PodInfo> ps = { pod("gone", "TERMINATED", 0.59) };
    QCOMPARE(totalCost(ps), 0.0);
    QCOMPARE(billingCount(ps), 0);
    QCOMPARE(strays(ps, "runpod").size(), 0);
}

void TestSlots::exitedPodStillCountsBecauseItStillCharges()
{
    // An EXITED pod has stopped computing but still holds its disk, and
    // Runpod still bills for it. It must appear in the total, or the app
    // tells the user they are paying nothing while they are paying.
    const QVector<PodInfo> ps = { pod("runpod-img-1204-2155", "EXITED", 0.59) };
    QVERIFY(qAbs(totalCost(ps) - 0.59) < 0.0001);
    QCOMPARE(billingCount(ps), 1);
}

QTEST_MAIN(TestSlots)
#include "test_slots.moc"
