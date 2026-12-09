#include <QApplication>
#include <QFont>

#include "MainWindow.h"
#include "Theme.h"

int main(int argc, char *argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("runpod-monitor"));
    app.setOrganizationName(QStringLiteral("camper"));

    // Same base font as jetson-monitor. Pixel sizes, not points, for the
    // reason set out in Theme.h: one known panel, GNOME text scale 1.0.
    QFont base(QLatin1String(Theme::fontFamily));
    base.setPixelSize(Theme::body);
    app.setFont(base);

    MainWindow w;
    w.show();
    return app.exec();
}
