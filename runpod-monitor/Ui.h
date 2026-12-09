#pragma once

// Shared widget helpers. These were file-local in MainWindow.cpp while there
// was one card; three cards need the same labels and wells, and a second copy
// would drift from the first the moment either is touched.

#include <QColor>
#include <QFont>
#include <QFrame>
#include <QLabel>
#include <QString>

#include "Theme.h"

namespace Ui {

inline QLabel *makeLabel(const QString &text, int px, const QColor &colour,
                         bool bold = false)
{
    auto *l = new QLabel(text);
    QFont f(QLatin1String(Theme::fontFamily));
    f.setPixelSize(px);
    f.setBold(bold);
    l->setFont(f);
    // border:none matters. QLabel derives from QFrame, so the `QFrame { ... }`
    // rule on the surrounding well matches every label inside it and draws a
    // box round each one.
    l->setStyleSheet(QStringLiteral("color:%1; background:transparent; border:none;")
                         .arg(colour.name()));
    return l;
}

inline QFrame *makeWell()
{
    auto *w = new QFrame;
    w->setStyleSheet(QStringLiteral(
        "QFrame { background:%1; border:1px solid %2; border-radius:8px; }")
        .arg(Theme::inset.name(), Theme::edge.name()));
    return w;
}

inline QString buttonStyle(const QColor &accent, bool primary)
{
    // Primary buttons carry the accent as a fill; secondary ones carry it as
    // an outline. Both keep the same label size so neither is harder to read
    // than the other -- emphasis comes from weight, never from size.
    if (primary) {
        return QStringLiteral(
            "QPushButton { background:%1; color:#0A0D12; border:none; border-radius:8px;"
            " padding:12px 18px; font-weight:bold; }"
            "QPushButton:disabled { background:%2; color:%3; }")
            .arg(accent.name(), Theme::inset.name(), Theme::textSecondary.name());
    }
    return QStringLiteral(
        "QPushButton { background:transparent; color:%1; border:2px solid %1;"
        " border-radius:8px; padding:12px 18px; font-weight:bold; }"
        "QPushButton:disabled { color:%2; border-color:%2; }")
        .arg(accent.name(), Theme::textSecondary.name());
}

inline QString comboStyle()
{
    return QStringLiteral(
        "QComboBox { background:%1; color:%2; border:1px solid %3; border-radius:6px;"
        " padding:8px 12px; }"
        "QComboBox QAbstractItemView { background:%1; color:%2; selection-background-color:%4;"
        " selection-color:#0A0D12; }")
        .arg(Theme::surface.name(), Theme::textPrimary.name(),
             Theme::edge.name(), Theme::interactive.name());
}

inline QString humanDuration(qint64 secs)
{
    if (secs < 0) secs = 0;
    const qint64 h = secs / 3600;
    const qint64 m = (secs % 3600) / 60;
    const qint64 s = secs % 60;
    if (h > 0)
        return QStringLiteral("%1h %2m").arg(h).arg(m, 2, 10, QLatin1Char('0'));
    return QStringLiteral("%1m %2s").arg(m).arg(s, 2, 10, QLatin1Char('0'));
}

} // namespace Ui
