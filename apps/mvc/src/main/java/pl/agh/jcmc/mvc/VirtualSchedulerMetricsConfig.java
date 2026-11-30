package pl.agh.jcmc.mvc;

import java.lang.management.ManagementFactory;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.binder.MeterBinder;
import jdk.management.VirtualThreadSchedulerMXBean;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration(proxyBeanMethods = false)
class VirtualSchedulerMetricsConfig {

    // A request's active-request metric starts only once its virtual thread is mounted, so under CPU overload
    // requests waiting in the virtual-thread scheduler are invisible to it; the scheduler queue shows them
    // (DECISIONS.md, D22). Registered in both MVC profiles; in platform it stays at 0.
    @Bean
    MeterBinder virtualThreadSchedulerMetrics() {
        VirtualThreadSchedulerMXBean bean = ManagementFactory.getPlatformMXBean(VirtualThreadSchedulerMXBean.class);
        return (MeterRegistry registry) -> {
            Gauge.builder("jvm.threads.virtual.queued", bean, VirtualThreadSchedulerMXBean::getQueuedVirtualThreadCount)
                    .description("Virtual threads queued in the scheduler, not mounted on a carrier")
                    .register(registry);
            Gauge.builder("jvm.threads.virtual.mounted", bean, VirtualThreadSchedulerMXBean::getMountedVirtualThreadCount)
                    .description("Virtual threads mounted on a carrier thread")
                    .register(registry);
        };
    }
}
