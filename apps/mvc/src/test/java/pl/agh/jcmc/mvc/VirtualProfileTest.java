package pl.agh.jcmc.mvc;

import static org.assertj.core.api.Assertions.assertThat;
import static pl.agh.jcmc.mvc.HttpTestSupport.get;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.ServerSocket;

import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalManagementPort;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"app.io-delay-ms=50", "app.bcrypt-cost=4"})
@ActiveProfiles("virtual")
class VirtualProfileTest {

    static final StubUpstream UPSTREAM = StubUpstream.start();
    static final int MANAGEMENT_PORT = freePort();

    @DynamicPropertySource
    static void upstream(DynamicPropertyRegistry registry) {
        registry.add("app.upstream-url", UPSTREAM::url);
        // A fixed port: Tomcat names a random-port connector "http-nio-auto-N", which hides which server a thread serves.
        registry.add("management.server.port", () -> MANAGEMENT_PORT);
    }

    static int freePort() {
        try (ServerSocket socket = new ServerSocket(0)) {
            return socket.getLocalPort();
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    @LocalServerPort
    int port;

    @LocalManagementPort
    int managementPort;

    @Test
    void requestsRunOnVirtualThreads() {
        assertThat(get(port, "/diag/thread").getBody()).contains("\"virtual\":true");
    }

    @Test
    void endpointsReturnSameResponsesAsPlatformProfile() {
        assertThat(get(port, "/io").getBody()).isEqualTo("{\"upstreamDelayMs\":50}");
        assertThat(get(port, "/cpu").getBody()).isEqualTo("{\"matches\":true}");
    }

    @Test
    void prometheusCarriesModelTag() {
        assertThat(get(managementPort, "/actuator/prometheus").getBody()).contains("model=\"virtual\"");
    }

    // Scrapes must not queue in the virtual-thread scheduler behind CPU-bound requests (DECISIONS.md, D22): the
    // management connector keeps a platform-thread executor, whose threads are named after its port.
    @Test
    void managementServerRunsOnPlatformThreads() {
        get(managementPort, "/actuator/health");
        assertThat(Thread.getAllStackTraces().keySet()).extracting(Thread::getName)
                .anyMatch(name -> name.startsWith("http-nio-" + managementPort + "-exec-"));
    }

    @Test
    void exposesVirtualSchedulerQueueMetric() {
        assertThat(get(managementPort, "/actuator/prometheus").getBody())
                .contains("jvm_threads_virtual_queued").contains("jvm_threads_virtual_mounted");
    }
}
