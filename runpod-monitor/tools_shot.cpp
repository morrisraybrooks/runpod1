// Dev-only: render the window offscreen to a PNG for layout review.
// Mirrors jetson-monitor's tools_shot.cpp so both apps are checked the same way.
#include <QApplication>
#include <QComboBox>
#include <QFont>
#include "MainWindow.h"
#include "Theme.h"

int main(int argc, char *argv[])
{
    QApplication app(argc, argv);
    QFont base(QLatin1String(Theme::fontFamily));
    base.setPixelSize(Theme::body);
    app.setFont(base);

    MainWindow w;
    // Match MainWindow's own resize() -- reviewing a layout at a size the
// app never uses hides exactly the overflow this tool exists to catch.
    w.resize(640, 950);
    w.show();

    // Optional second argument selects the MAKE row, so both modes can be
    // reviewed without clicking: rp-shot out.png 1  ->  Pictures.
    if (argc > 2) {
        const int kind = QString::fromLocal8Bit(argv[2]).toInt();
        const QList<QComboBox *> boxes = w.findChildren<QComboBox *>();
        if (!boxes.isEmpty())
            boxes.first()->setCurrentIndex(kind);   // MAKE is the first combo
        app.processEvents();
    }
    // One event turn so layouts settle before the grab.
    app.processEvents();
    const QString out = argc > 1 ? QString::fromLocal8Bit(argv[1])
                                 : QStringLiteral("/tmp/runpod-monitor.png");
    w.grab().save(out);
    return 0;
}
