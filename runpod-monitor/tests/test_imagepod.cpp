// Tests for the image-pod container command.
//
// This is the piece most worth testing: it cannot be checked by running the
// app without renting a GPU, and every mistake in it costs real money -- a
// pod that boots, downloads 14 GB, fails to start a server and then bills
// until somebody notices.

#include <QtTest>

#include "ImagePod.h"

class TestImagePod : public QObject {
    Q_OBJECT

private slots:
    void entrypointIsOverriddenBecauseTheImageRunsTheCli();
    void scriptTravelsInsideEntrypointNotArgs();
    void downloadUrlMatchesHuggingFaceResolvePattern();
    void sdServerIsLoopbackOnlyBehindNginx();
    void jetsonMemoryWorkaroundsAreNotCarriedOver();
    void bootstrapInstallsCurlBeforeUsingIt();
    void bootstrapStopsOnFailureAndExecsTheServer();
    void nginxRewritesHostSoTheOriginCheckAlwaysPasses();
    void invalidSpecProducesNothing();
};

void TestImagePod::entrypointIsOverriddenBecauseTheImageRunsTheCli()
{
    // ghcr.io/leejet/stable-diffusion.cpp has ENTRYPOINT [ "/sd-cli" ]. Left
    // alone, the server flags would go to the one-shot CLI: it would render a
    // single image, exit 0, and the pod would look like it crashed.
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("r/x");
    s.hfFile = QStringLiteral("f.safetensors");
    const QStringList e = ImagePod::command(s);
    QCOMPARE(e.size(), 3);
    QCOMPARE(e.at(0), QStringLiteral("/bin/sh"));
    QCOMPARE(e.at(1), QStringLiteral("-c"));
    QVERIFY(e.at(2).contains(QStringLiteral("exec /sd-server")));
    QVERIFY(ImagePod::image().contains(QStringLiteral("stable-diffusion.cpp")));
    QVERIFY(!ImagePod::image().endsWith(QStringLiteral(":latest")));  // 404s
}

void TestImagePod::scriptTravelsInsideEntrypointNotArgs()
{
    // Regression: the first build sent entrypoint ["/bin/sh","-c"] AND the
    // script as args. The live API rejects that with
    //   400 "`args` conflicts with `entrypoint`/`cmd`; they encode the same
    //        field and must describe the same command"
    // So the script must be the THIRD element of the entrypoint array, and
    // there must be nothing left for a caller to pass as args.
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("cyberdelia/CyberRealisticPony");
    s.hfFile = QStringLiteral("CyberRealisticPony_V18.0_F16.safetensors");

    const QStringList cmd = ImagePod::command(s);
    QCOMPARE(cmd.size(), 3);
    QCOMPARE(cmd.at(2), ImagePod::bootstrap(s));   // the whole script, in place

    // An invalid spec must yield no command at all rather than a bare shell
    // that would start, do nothing, and bill.
    QVERIFY(ImagePod::command(ImagePodSpec{}).isEmpty());
}

void TestImagePod::downloadUrlMatchesHuggingFaceResolvePattern()
{
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("cyberdelia/CyberRealisticPony");
    s.hfFile = QStringLiteral("CyberRealisticPony_V18.0_F16.safetensors");
    QCOMPARE(ImagePod::downloadUrl(s),
             QStringLiteral("https://huggingface.co/cyberdelia/CyberRealisticPony"
                            "/resolve/main/CyberRealisticPony_V18.0_F16.safetensors"));
}

void TestImagePod::sdServerIsLoopbackOnlyBehindNginx()
{
    // Deliberately 127.0.0.1, the REVERSE of the first design. nginx owns the
    // port Runpod proxies to and is sd-server's only client, so sd-server
    // never needs to be reachable from outside the container -- and that is
    // what makes the Host header it sees predictable.
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("r/x");
    s.hfFile = QStringLiteral("f.safetensors");
    const QStringList a = ImagePod::serverArgs(s);

    const int ipAt = a.indexOf(QStringLiteral("--listen-ip"));
    QVERIFY(ipAt >= 0);
    QCOMPARE(a.at(ipAt + 1), QStringLiteral("127.0.0.1"));

    const int portAt = a.indexOf(QStringLiteral("--listen-port"));
    QVERIFY(portAt >= 0);
    QVERIFY2(a.at(portAt + 1) != QString::number(s.port),
             "sd-server must NOT sit on the public port; nginx does");

    // The origin flag is gone: guessing the proxy's Host failed twice, and
    // rewriting it removes any need to know the value.
    QVERIFY(!a.contains(QStringLiteral("--cors-origins")));
}

void TestImagePod::jetsonMemoryWorkaroundsAreNotCarriedOver()
{
    // These exist on the Jetson because 7.6 GB is shared between CPU and GPU.
    // Copying them to a 48 GB card would push clip and VAE onto the CPU and
    // cap VRAM at 1.8 GB -- paying for an A40 and then refusing to use it.
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("r/x");
    s.hfFile = QStringLiteral("f.safetensors");
    const QString joined = ImagePod::serverArgs(s).join(QLatin1Char(' '));

    for (const char *flag : {"--offload-to-cpu", "--clip-on-cpu", "--vae-on-cpu",
                             "--max-vram", "--vae-tiling"}) {
        QVERIFY2(!joined.contains(QLatin1String(flag)),
                 qPrintable(QStringLiteral("Jetson-only flag leaked into the pod: %1")
                            .arg(QLatin1String(flag))));
    }
}

void TestImagePod::bootstrapInstallsCurlBeforeUsingIt()
{
    // The runtime image installs only libgomp1; there is no curl and no wget.
    // Fetching before installing would fail instantly on a pod that has
    // already started billing.
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("r/x");
    s.hfFile = QStringLiteral("f.safetensors");
    const QString b = ImagePod::bootstrap(s);

    const int install = b.indexOf(QStringLiteral("install -y -qq"));
    const int use     = b.indexOf(QStringLiteral("curl -fL"));
    QVERIFY(install >= 0);
    QVERIFY(use > install);        // order matters, not just presence
}

void TestImagePod::bootstrapStopsOnFailureAndExecsTheServer()
{
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("r/x");
    s.hfFile = QStringLiteral("f.safetensors");
    const QString b = ImagePod::bootstrap(s);

    QVERIFY(b.startsWith(QStringLiteral("set -e")));
    // -f so a 404 fails here rather than writing an HTML page to the
    // checkpoint path and failing much later as a corrupt model.
    QVERIFY(b.contains(QStringLiteral("curl -fL")));
    // exec, so a stop signal reaches sd-server and not the wrapper shell.
    QVERIFY(b.contains(QStringLiteral("exec /sd-server")));
    QVERIFY(b.contains(QStringLiteral("--retry")));
}

void TestImagePod::nginxRewritesHostSoTheOriginCheckAlwaysPasses()
{
    // The 403 that cost three live pods. sd-server accepts a request only if
    // it recognises Host (examples/server/server_access.cpp):
    //     if (host == "localhost" || host == listen_ip) return true;
    // Runpod's proxy sends something else, and naming that something in
    // --cors-origins failed twice: the match is an exact std::find with no
    // wildcards, and the real value cannot be observed from outside the pod.
    //
    // Rewriting Host to "localhost" makes the check pass unconditionally, so
    // none of it has to be known.
    ImagePodSpec s;
    s.hfRepo = QStringLiteral("r/x");
    s.hfFile = QStringLiteral("f.safetensors");
    const QString b = ImagePod::bootstrap(s);

    QVERIFY(b.contains(QStringLiteral("nginx")));
    QVERIFY2(b.contains(QStringLiteral("proxy_set_header Host localhost")),
             "the Host rewrite IS the fix");
    QVERIFY(b.contains(QStringLiteral("proxy_pass http://127.0.0.1:")));

    // The same function rejects outright when Origin or Sec-Fetch-Site
    // appears more than once, which a proxy chain can easily cause. Clearing
    // both removes that failure mode as well.
    QVERIFY(b.contains(QStringLiteral("proxy_set_header Origin \"\"")));
    QVERIFY(b.contains(QStringLiteral("proxy_set_header Sec-Fetch-Site \"\"")));

    // nginx is validated before it starts, and both happen before sd-server
    // execs -- otherwise a bad config appears as a silent 502 much later.
    const int tst   = b.indexOf(QStringLiteral("nginx -t"));
    const int start = b.indexOf(QStringLiteral(" && nginx && "));
    const int exec  = b.indexOf(QStringLiteral("exec /sd-server"));
    QVERIFY(tst > 0);
    QVERIFY(start > tst);
    QVERIFY(exec > start);

    // Generation takes minutes and img2img posts base64 images.
    QVERIFY(b.contains(QStringLiteral("proxy_read_timeout")));
    QVERIFY(b.contains(QStringLiteral("client_max_body_size")));

    // Backslash-escaped quotes would make nginx -t fail and kill the pod.
    // The shell's single quotes already protect them.
    QVERIFY2(!b.contains(QStringLiteral("\\\"")),
             "nginx config must not contain backslash-escaped quotes");
}

void TestImagePod::invalidSpecProducesNothing()
{
    // An empty spec must not yield a half-built command that would run and
    // bill. Better to produce nothing and let the UI refuse.
    ImagePodSpec empty;
    QVERIFY(!empty.isValid());
    QVERIFY(ImagePod::bootstrap(empty).isEmpty());
    QVERIFY(ImagePod::downloadUrl(empty).isEmpty());

    ImagePodSpec halfA;
    halfA.hfRepo = QStringLiteral("r/x");          // no file
    QVERIFY(!halfA.isValid());
    QVERIFY(ImagePod::bootstrap(halfA).isEmpty());
}

QTEST_MAIN(TestImagePod)
#include "test_imagepod.moc"
