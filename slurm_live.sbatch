#!/bin/bash -l
#SBATCH --job-name=trig_tde_sara
#SBATCH --clusters=notchpeak
#SBATCH --account=sdss-np
#SBATCH --partition=sdss-np
#SBATCH --qos=sdss-np
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=4G
#SBATCH --time=00:45:00
#SBATCH --output=/uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due/selectors/u6080952/trig_tde_sara/slurm-%x-%j.out
#SBATCH --open-mode=append
#SBATCH --export=ALL

set -eo pipefail
tde_lmod_root=/uufs/chpc.utah.edu/sys/installdir/lmod/9.4.2-r8
for tde_init in "$tde_lmod_root/init/bash" "$tde_lmod_root/lmod/init/bash" "$tde_lmod_root/lmod/lmod/init/bash"; do
    if [[ -r "$tde_init" ]]; then
        source "$tde_init"
        break
    fi
done
module load python/3.12.4
export DUE_ROOT="${DUE_ROOT:-/uufs/chpc.utah.edu/common/home/sdss10/sdss6work/due}"
export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
export PYTHONUNBUFFERED=1
cd "$DUE_ROOT/selectors/u6080952/trig_tde_sara"
if [[ ! -r "${TDE_ENV_FILE:-$HOME/TDE_private/credentials.env}" ]]; then
    echo "Missing private credentials: ~/TDE_private/credentials.env"
    exit 1
fi
exec bash ./run_utah.sh "$@"
