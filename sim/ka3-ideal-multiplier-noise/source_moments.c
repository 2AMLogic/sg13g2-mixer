/* White-source diagnostic for the pinned ngspice 46 source tree.
 * Consume the same unit-amplitude variates as trnoise_state_gen and measure
 * their power before the circuit solver, interpolation or spectral analysis.
 * Build instructions and interpretation are in the KA3 README.
 */
#include <stdio.h>
#include <stdlib.h>

#include "ngspice/ngspice.h"
#include "ngspice/randnumb.h"
#include "ngspice/wallace.h"

#if !defined(WaGauss) || defined(FastRand)
#error "This probe requires the default ngspice 46 TRNOISE source."
#endif

/* The standalone probe has no simulator frontend to handle allocation errors. */
void controlled_exit(int status)
{
    exit(status);
}

int main(void)
{
    const int window = 524288;  /* 6.5536 us at the default 12.5 ps knot spacing */
    const int block = 32 * window;
    initw();
    /* TRNOISE starts with a deterministic zero at time zero. */
    for (int i = 1; i < window / 2; ++i) {
        (void)GaussWa;
    }
    for (int group = 0; group < 8; ++group) {
        double energy = 0.0;
        for (int i = 0; i < block; ++i) {
            double value = GaussWa;
            energy += value * value;
        }
        printf("%d %.10f\n", group + 1, energy / block);
    }
    destroy_wallace();
    return 0;
}
