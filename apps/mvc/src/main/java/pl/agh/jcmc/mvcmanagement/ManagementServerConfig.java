package pl.agh.jcmc.mvcmanagement;

import org.springframework.boot.actuate.autoconfigure.web.ManagementContextConfiguration;
import org.springframework.boot.actuate.autoconfigure.web.ManagementContextType;
import org.springframework.boot.tomcat.ConfigurableTomcatWebServerFactory;
import org.springframework.boot.web.server.WebServerFactoryCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.core.Ordered;

// Child (management) context only; kept outside pl.agh.jcmc.mvc so component scanning does not apply it to the
// request server as well.
@ManagementContextConfiguration(value = ManagementContextType.CHILD, proxyBeanMethods = false)
class ManagementServerConfig {

    // spring.threads.virtual.enabled also gives the management connector a virtual-thread executor. Under CPU
    // overload scrapes then wait in the virtual-thread scheduler behind bcrypt requests and Prometheus loses
    // minutes of SUT metrics. Without an executor Tomcat creates its own platform-thread pool (DECISIONS.md, D22).
    @Bean
    WebServerFactoryCustomizer<ConfigurableTomcatWebServerFactory> managementPlatformThreads() {
        return new PlatformThreadsCustomizer();
    }

    static class PlatformThreadsCustomizer
            implements WebServerFactoryCustomizer<ConfigurableTomcatWebServerFactory>, Ordered {

        @Override
        public void customize(ConfigurableTomcatWebServerFactory factory) {
            factory.addProtocolHandlerCustomizers(handler -> handler.setExecutor(null));
        }

        @Override
        public int getOrder() {
            return Ordered.LOWEST_PRECEDENCE;
        }
    }
}
