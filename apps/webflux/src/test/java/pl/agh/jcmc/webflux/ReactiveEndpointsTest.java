package pl.agh.jcmc.webflux;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalManagementPort;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.client.reactive.JdkClientHttpConnector;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.reactive.server.WebTestClient;
import org.springframework.web.reactive.function.client.WebClient;

// Runs with BlockHound installed (blockhound-junit-platform): a blocking call on an event-loop or
// parallel thread would fail the request with 500 and thus the test.
// The test client uses the JDK connector so that it creates no Reactor Netty threads of its own.
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"app.io-delay-ms=100", "app.bcrypt-cost=4"})
class ReactiveEndpointsTest {

    static final StubUpstream UPSTREAM = StubUpstream.start();
    static final Pattern EVENT_LOOP_THREAD = Pattern.compile("([a-z]+-http-(?:nio|epoll))-\\d+");

    @DynamicPropertySource
    static void upstream(DynamicPropertyRegistry registry) {
        registry.add("app.upstream-url", UPSTREAM::url);
    }

    @LocalServerPort
    int port;

    @LocalManagementPort
    int managementPort;

    WebTestClient client;

    WebTestClient management;

    @Autowired
    WebClient upstreamWebClient;

    @BeforeEach
    void client() {
        client = WebTestClient.bindToServer(new JdkClientHttpConnector()).baseUrl("http://localhost:" + port)
                .responseTimeout(Duration.ofSeconds(10)).build();
        management = WebTestClient.bindToServer(new JdkClientHttpConnector())
                .baseUrl("http://localhost:" + managementPort).build();
    }

    @Test
    void ioCallsUpstreamWithConfiguredDelay() {
        long start = System.nanoTime();

        client.get().uri("/io").exchange()
                .expectStatus().isOk()
                .expectBody(String.class).isEqualTo("{\"upstreamDelayMs\":100}");

        assertThat((System.nanoTime() - start) / 1_000_000).isGreaterThanOrEqualTo(100);
    }

    @Test
    void cpuVerifiesBcryptHash() {
        client.get().uri("/cpu").exchange()
                .expectStatus().isOk()
                .expectBody(String.class).isEqualTo("{\"matches\":true}");
    }

    @Test
    void requestsRunOnNettyEventLoop() {
        client.get().uri("/diag/thread").exchange()
                .expectStatus().isOk()
                .expectBody(String.class).value(body -> assertThat(body)
                        .contains("\"virtual\":false").containsPattern(EVENT_LOOP_THREAD.pattern()));
    }

    // The upstream client must run on the request server's event-loop group (DECISIONS.md, D14): its response
    // callback has to arrive on a thread of the group that serves /diag/thread. Thread prefixes depend on the
    // platform (webflux-http-nio in Windows tests, reactor-http-epoll in the container). The management server
    // has a loop group of its own (D20), so counting groups no longer works.
    @Test
    void upstreamClientSharesServerEventLoop() {
        String serverThread = client.get().uri("/diag/thread").exchange()
                .expectStatus().isOk()
                .expectBody(String.class).returnResult().getResponseBody();
        String clientThread = upstreamWebClient.get().uri("/delay?ms=1")
                .exchangeToMono(response -> response.releaseBody().thenReturn(Thread.currentThread().getName()))
                .block(Duration.ofSeconds(5));

        assertThat(loopGroup(clientThread)).isEqualTo(loopGroup(serverThread));
    }

    private static String loopGroup(String text) {
        Matcher m = EVENT_LOOP_THREAD.matcher(text);
        assertThat(m.find()).as("event-loop thread in %s", text).isTrue();
        return m.group(1);
    }

    @Test
    void exposesPrometheusMetricsWithModelTag() {
        client.get().uri("/cpu").exchange().expectStatus().isOk();

        management.get().uri("/actuator/prometheus").exchange()
                .expectStatus().isOk()
                .expectBody(String.class).value(body -> assertThat(body)
                        .contains("http_server_requests_seconds_count")
                        .contains("http_server_requests_active_seconds_count")
                        .contains("model=\"reactive\""));
    }

    @Test
    void healthIsUp() {
        management.get().uri("/actuator/health").exchange()
                .expectStatus().isOk()
                .expectBody(String.class).value(body -> assertThat(body).contains("\"UP\""));
    }

    // Actuator lives only on the management port, outside the measured server (DECISIONS.md, D20).
    @Test
    void actuatorIsNotServedOnRequestPort() {
        assertThat(managementPort).isNotEqualTo(port);
        client.get().uri("/actuator/prometheus").exchange().expectStatus().isNotFound();
    }
}
