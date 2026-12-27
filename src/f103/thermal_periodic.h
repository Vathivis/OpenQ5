#ifndef OPENQ5_THERMAL_PERIODIC_H
#define OPENQ5_THERMAL_PERIODIC_H

void q5_periodic_service(void);
void q5_wait_motion(void);
void q5_idle_service(void);
void q5_clear_service_flag(void);
void q5_wake_display(void);
void q5_report_busy(int state);

#endif
