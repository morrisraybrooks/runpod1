#include "Theme.h"

#include <QStringList>
#include <cmath>

namespace {

// WCAG relative luminance: undo the sRGB transfer curve per channel, then
// weight by the CIE luminous efficiency coefficients.
double relativeLuminance(const QColor &c)
{
    auto lin = [](double v) {
        return v <= 0.03928 ? v / 12.92 : std::pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * lin(c.redF()) + 0.7152 * lin(c.greenF()) + 0.0722 * lin(c.blueF());
}

} // namespace

namespace Theme {

double contrastRatio(const QColor &fg, const QColor &bg)
{
    const double l1 = relativeLuminance(fg);
    const double l2 = relativeLuminance(bg);
    const double hi = std::max(l1, l2);
    const double lo = std::min(l1, l2);
    return (hi + 0.05) / (lo + 0.05);
}

QString globalStyleSheet()
{
    // Every font-size here is at or above Theme::caption; test_theme.cpp
    // enforces that. Widget backgrounds are opaque on purpose -- see the note
    // on globalStyleSheet() in Theme.h.
    return QString(R"(
        QWidget {
            background: %1;
            color: %2;
            font-family: "Noto Sans";
            font-size: %5px;
        }
        QMainWindow, QDialog, QMessageBox, QMenu {
            background: %1;
        }
        /* The only transparent widgets in the app: the wallpaper and the two
           page shells that sit directly on it. Every widget that holds text
           keeps an opaque background, which is what guarantees contrast --
           the old build made *everything* transparent and could not. */
        Background, ColumnPage, MorePage { background: transparent; }
        QStackedWidget { background: transparent; }
        /* Row paints its own translucent surface; the plain containers inside
           it must not paint an opaque one on top, or the picture is blocked
           and only the seams between rows show through. Buttons, combos and
           wells keep their own opaque backgrounds -- those are the surfaces
           text is read on, and the contrast test is computed from them. */
        /* Two levels deep, not one: a Row holds a stack host, and the stack
           host holds the title line. Clearing only the direct children left
           the title lines opaque, which is what banded the picture into
           horizontal strips. */
        Row > QWidget,
        Row > QWidget > QWidget,
        Row > QWidget > QWidget > QWidget { background: transparent; }
        QLabel {
            background: transparent;
            font-size: %6px;
        }
        QPushButton {
            background: %3;
            color: %2;
            border: 1px solid %9;
            border-radius: 6px;
            padding: 7px 14px;
            font-size: %6px;
            font-weight: 600;
        }
        QPushButton:hover    { background: %4; color: %1; border-color: %4; }
        QPushButton:focus    { border: 3px solid %4; }
        QPushButton:disabled { color: %7; border-color: %9; background: %3; }
        /* The one action you came to the panel to take. */
        QPushButton[primary="true"] {
            background: %4; color: %1; border: 1px solid %4; font-weight: 700;
        }
        QPushButton[primary="true"]:hover    { background: %2; border-color: %2; }
        QPushButton[primary="true"]:disabled { background: %3; color: %7; border-color: %9; }
        QComboBox {
            background: %10;
            color: %2;
            border: 1px solid %9;
            border-radius: 6px;
            padding: 7px 12px;
            font-size: %8px;
        }
        QComboBox:focus { border: 2px solid %4; }
        QComboBox::drop-down { border: none; width: 34px; }
        QComboBox QAbstractItemView {
            background: %3;
            color: %2;
            selection-background-color: %4;
            font-size: %6px;
        }
        QProgressBar {
            background: %10;
            color: %2;
            border: 2px solid %7;
            border-radius: 6px;
            text-align: center;
            font-size: %5px;
            font-weight: bold;
        }
        QProgressBar::chunk { background: %4; }
        QStatusBar { color: %2; font-size: %5px; }
        QScrollArea, QScrollArea > QWidget > QWidget { background: %3; }
    )")
        .arg(bgDeep.name())        // %1
        .arg(textPrimary.name())   // %2
        .arg(surface.name())       // %3
        .arg(interactive.name())   // %4
        .arg(caption)              // %5
        .arg(body)                 // %6
        .arg(stateStopped.name())  // %7  disabled/secondary outline
        .arg(h1)                   // %8
        .arg(edge.name())          // %9  hairline
        .arg(inset.name());        // %10 recessed well
}

} // namespace Theme
