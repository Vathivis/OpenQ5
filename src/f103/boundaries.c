#include "boundaries.h"

// Default for isolated comparisons. A caller has no reply until a test
// or a separately linked service provides one. Keep this archive member
// separate so a provider can define the same interface at link time.
int openq5_resume(OpenQ5Boundary site, void *state) {
	(void)site;
	(void)state;
	return 0;
}
