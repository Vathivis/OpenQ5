#ifndef OPENQ5_THERMAL_REPORT_H
#define OPENQ5_THERMAL_REPORT_H

void q5_report_temperature(int raw);
void q5_periodic_temperature_report(void);
int q5_report_heater_error(void);

#endif
