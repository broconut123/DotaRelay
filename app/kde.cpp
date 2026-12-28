#include <KGlobalAccel>
#include <KWayland/Client/fakeinput.h>
#include <KWayland/Client/plasmawindowmanagement.h>
#include <KWayland/Client/registry.h>
#include <LayerShellQt/Window>
#include <QAction>
#include <QApplication>
#include <QFile>
#include <QKeyEvent>
#include <QLabel>
#include <QScreen>
#include <QSocketNotifier>
#include <QTimer>
#include <QWindow>
#include <iostream>
#include <linux/input-event-codes.h>
#include <unistd.h>
using namespace KWayland::Client;
int main(int argc, char **argv) {
  QApplication app(argc, argv);
  app.setApplicationName("dotarelay");
  auto way = app.nativeInterface<QNativeInterface::QWaylandApplication>();
  if (!way)
    return 1;
  app.setQuitOnLastWindowClosed(false);
  QLabel hud;
  hud.setWindowFlags(Qt::FramelessWindowHint | Qt::WindowTransparentForInput |
                     Qt::WindowDoesNotAcceptFocus);
  hud.setAttribute(Qt::WA_TranslucentBackground);
  hud.setAttribute(Qt::WA_ShowWithoutActivating);
  hud.setTextFormat(Qt::RichText);
  hud.setStyleSheet("QLabel "
                    "{background:rgba(10,18,28,216);color:#ffffff;padding:9px;"
                    "border-radius:8px;}");
  hud.setWordWrap(true);
  hud.setFixedWidth(qMin(590, app.primaryScreen()->geometry().width() / 2));
  hud.winId();
  using Layer = LayerShellQt::Window;
  auto layer = Layer::get(hud.windowHandle());
  layer->setScope("dotarelay");
  layer->setLayer(Layer::LayerOverlay);
  layer->setKeyboardInteractivity(Layer::KeyboardInteractivityNone);
  layer->setAnchors(Layer::Anchors(Layer::AnchorTop) | Layer::AnchorLeft);
  layer->setExclusiveZone(-1);
  layer->setWantsToBeOnActiveScreen(true);
  Registry registry;
  std::function<void()> refresh;
  PlasmaWindowManagement *wm = nullptr;
  FakeInput *input = nullptr;
  QObject::connect(
      &registry, &Registry::plasmaWindowManagementAnnounced,
      [&](auto n, auto v) {
        wm = registry.createPlasmaWindowManagement(n, v, &registry);
        QObject::connect(wm, &PlasmaWindowManagement::activeWindowChanged, &app,
                         [&] { refresh(); });
        QTimer::singleShot(300, &app, [&] { refresh(); });
      });
  QObject::connect(
      &registry, &Registry::fakeInputAnnounced, [&](auto n, auto v) {
        // KWayland binds v4 but sends a v5 destroy request. Let disconnect free
        // this proxy.
        input = registry.createFakeInput(n, v, nullptr);
        input->authenticate("Dota Chat Translator",
                            "Translate the focused Dota chat draft");
      });
  registry.create(way->display());
  registry.setup();
  auto focused = [&]() -> QByteArray {
    auto w = wm ? wm->activeWindow() : nullptr;
    if (!w || !w->isActive())
      return {};
    QFile proc(QString("/proc/%1/comm").arg(w->pid()));
    if (!proc.open(QIODevice::ReadOnly) || proc.readAll().trimmed() != "dota2")
      return {};
    return w->uuid();
  };
  QAction action("Translate Dota chat", &app);
  action.setObjectName("translate-draft");
  QList<QKeySequence> keys;
  QByteArray current;
  QByteArray armed;
  refresh = [&] {
    auto id = focused();
    if (id == current)
      return;
    current = id;
    armed.clear();
    hud.hide();
    std::cout << "focus " << id.constData() << std::endl;
    if (current.isEmpty())
      KGlobalAccel::self()->removeAllShortcuts(&action);
    else if (!keys.empty() && input) {
      auto accel = KGlobalAccel::self();
      if (!accel->setShortcut(&action, keys, KGlobalAccel::NoAutoloading) ||
          accel->shortcut(&action) != keys)
        std::cout << "failed" << std::endl;
    }
  };
  QObject::connect(
      KGlobalAccel::self(), &KGlobalAccel::globalShortcutActiveChanged,
      [&](QAction *a, bool down) {
        if (a != &action)
          return;
        if (down) {
          armed = focused();
          return;
        }
        if (!armed.isEmpty() && armed == focused() && armed == current)
          std::cout << "trigger " << armed.constData() << std::endl;
        armed.clear();
      });
  QTimer::singleShot(600, &app, [&] {
    std::cout << (wm && input ? "ready" : "unavailable") << std::endl;
  });
  QByteArray buffer;
  QSocketNotifier in(0, QSocketNotifier::Read);
  QObject::connect(&in, &QSocketNotifier::activated, [&] {
    char chunk[8192];
    auto count = read(0, chunk, sizeof(chunk));
    if (count <= 0) {
      app.quit();
      return;
    }
    buffer.append(chunk, count);
    while (buffer.contains('\n')) {
      auto end = buffer.indexOf('\n');
      auto args = buffer.left(end).split(' ');
      buffer.remove(0, end + 1);
      if (args.first() == "hide") {
        hud.hide();
        continue;
      }
      if (args.first() == "hud" && args.size() == 6) {
        if (args[1] != "preview" && (args[1] != focused() || args[1].isEmpty()))
          continue;
        auto bounds = app.primaryScreen()->geometry();
        hud.setFont(QFont("Noto Sans", args[4].toInt()));
        hud.setText(QString::fromUtf8(QByteArray::fromBase64(args[5])));
        int h = hud.heightForWidth(hud.width());
        hud.setFixedHeight(h);
        layer->setMargins(QMargins(
            qBound(0, bounds.width() * args[2].toInt() / 100,
                   bounds.width() - hud.width()),
            qMax(0, bounds.height() * args[3].toInt() / 100 - h), 0, 0));
        hud.show();
        continue;
      }
      auto id = focused();
      if (args.first() == "config") {
        if (!current.isEmpty())
          KGlobalAccel::self()->removeAllShortcuts(&action);
        current.clear();
        keys.clear();
        for (auto s : args.mid(1)) {
          auto k = QKeySequence::fromString(QString::fromUtf8(s));
          if (!k.isEmpty() && !keys.contains(k))
            keys.append(k);
        }
        refresh();
      } else if (args.first() == "status") {
        std::cout << "status " << (wm ? "wm" : "-") << " "
                  << (input ? "input" : "-") << " " << id.constData()
                  << std::endl;
      } else if (input && !id.isEmpty() && args.size() == 2 &&
                 args.last() == id) {
        int code =
            QMap<QByteArray, int>{
                {"a", KEY_A}, {"c", KEY_C}, {"v", KEY_V}, {"Return", KEY_ENTER}}
                .value(args.first());
        if (!code) {
          std::cout << "cancel" << std::endl;
          continue;
        }
        if (code != KEY_ENTER)
          input->requestKeyboardKeyPress(KEY_LEFTCTRL);
        input->requestKeyboardKeyPress(code);
        input->requestKeyboardKeyRelease(code);
        if (code != KEY_ENTER)
          input->requestKeyboardKeyRelease(KEY_LEFTCTRL);
        std::cout << "ok" << std::endl;
      } else
        std::cout << "cancel" << std::endl;
    }
  });
  int result = app.exec();
  if (!current.isEmpty())
    KGlobalAccel::self()->removeAllShortcuts(&action);
  return result;
}
