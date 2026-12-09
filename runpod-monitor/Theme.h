#pragma once

// Visual tokens for Runpod Monitor.
//
// Copied verbatim from jetson-monitor so the two apps are visually identical.
// If the scale changes there, copy it here too -- they are deliberately twins.
//
// Target: a 50-inch 1920x1080 panel (1110 mm x 620 mm, about 44 DPI) viewed
// from roughly 8 ft, by a user with low vision. One pixel is 0.578 mm, so the
// old 13-17 px type rendered about 7.5 mm tall -- roughly 10 arcmin of visual
// angle, which is why the app was unreadable. See
// docs/2026-11-28-tv-redesign-design.md.
//
// Sizes are a modular scale: base 18 px, ratio 1.25 (major third).
// Four steps only. Anything that needs a size picks the nearest step; do not
// invent intermediate values.
//
// HISTORY -- read before changing these. An earlier draft used base 48 with a
// fullscreen window, reasoning from the 8 ft viewing distance. Morris rejected
// it outright: he had already said the old 1400x900 window was too big, and
// fullscreen made it worse. He wants a SMALL window. Big type and a small
// window are not in conflict -- the window simply holds fewer, larger rows --
// but the type has to fit the window, so the scale came down with it.
//
// Brought down a second time (48 -> 24 -> 18 base) when he said the type was
// "still kinda big and clunky". Note this is still well above the 13-14 px
// the app originally used, which he could not read. If a future change wants
// to move these again, add a size control instead of guessing a third time.
//
// These are PIXEL sizes, set with QFont::setPixelSize, which is a deliberate
// exception to the usual "prefer point sizes so the OS scale factor applies".
// The target is one fixed, known panel and GNOME's text-scaling-factor is 1.0,
// so pixel sizes are predictable here and point sizes are not.

#include <QColor>
#include <QString>

namespace Theme {

// --- Type scale (px) ---
constexpr int display = 28;   // screen heading
constexpr int h1      = 22;   // row titles
constexpr int body    = 18;   // status text, button labels
constexpr int caption = 14;   // units, sizes, secondary detail -- THE FLOOR

// --- Colour, by role ---
//
// Named for the job the colour does, never for how it looks, so call sites
// read as intent. Contrast against `surface` is enforced by
// tests/test_theme.cpp; all of these clear WCAG AA for large text.
//
// Two rules these tokens exist to support:
//  * Colour NEVER carries state on its own -- every state pairs one of these
//    with a glyph and a word (see Row::setState). A deuteranopic user and a
//    screen reader both get the state.
//  * `interactive` marks things that can be activated, and nothing else.
//    Using it decoratively trains the eye to click things that do nothing.

// Read as an equipment panel, not a stack of cards: a dark face, recessed
// wells for readings, raised areas for controls, and signal colours borrowed
// from instrumentation rather than from a web palette.
const QColor bgDeep        ("#0A0D12");  // the space around the panel
const QColor surface       ("#171C24");  // the panel face
const QColor inset         ("#10141A");  // recessed wells (readings, controls)
const QColor edge          ("#232A35");  // hairline between zones
const QColor textPrimary   ("#F2F6FB");
const QColor textSecondary ("#9AA7BA");
const QColor stateRunning  ("#3DDC84");
const QColor stateStopped  ("#7A8699");  // neutral: stopped is not an error
const QColor stateError    ("#FF6B5E");
const QColor stateWarn     ("#FFBF47");
const QColor interactive   ("#5AB4F0");

// One family, weights carrying the hierarchy. Noto Sans over the system
// default for a larger x-height and more open apertures -- at 8 ft those
// matter more than how fashionable the face is.
const char *const fontFamily = "Noto Sans";

// WCAG 2.x contrast ratio, 1.0 (identical) to 21.0 (black on white).
double contrastRatio(const QColor &fg, const QColor &bg);

// The application-wide stylesheet. Replaces the old inline sheet, which set
// `background: transparent` on every QWidget so the photo background showed
// through -- the reason text contrast could not be guaranteed anywhere.
QString globalStyleSheet();

} // namespace Theme
