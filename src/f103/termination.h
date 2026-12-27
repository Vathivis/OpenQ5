#ifndef OPENQ5_TERMINATION_H
#define OPENQ5_TERMINATION_H

_Noreturn void q5_runtime_exit(int status);
_Noreturn void q5_startup_error(void);
_Noreturn void q5_application_exit(int status);

#endif
