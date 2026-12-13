"""Generate and compile an eMMC-specific recovery hook. No automatic discovery or mounting."""
def integrate(source):
    start=source.index('    def prepare(photos, archive):',source.index('def run_recovery('))
    stop=source.index('    lock = os.open(state,',start)
    verify_call='run_transaction(boot_dir, state, prepare, photo_tools["verify_staged_photos"], restore)'
    if source.count(verify_call)!=1 or 'check_filesystem(active, "CARIBOU_SYSTEM")' not in source[start:stop]:
        raise ValueError('unknown eMMC recovery controller')
    source=source[:start]+'''    # NVMe stays offline throughout normal eMMC recovery except for these verified mounts.
    location = service_root / "caribou-nvme"
    manager = runpy.run_path(str(location / "caribou-nvme.py"))

    def verify_volume(archive):
        manager["confirm"](location)

    def prepare(photos, archive):
        check_filesystem(active, "CARIBOU_SYSTEM")
        report("Checking Caribou storage.", display=display, percent=0)
        verify_volume(archive)

    def restore(photos, archive):
        replace_main(active, service_root / "pristine-root.img", recovery.device, size, sha256, root_io, display=display)
        check_filesystem(active, "CARIBOU_SYSTEM")
        report("Setting up Caribou storage.", display=display, percent=90)
        with mount_partition(active, runtime / "active", writable=True) as fresh:
            manager["after_reset"](fresh, location, photos)

'''+source[stop:]
    source=source.replace(verify_call,'run_transaction(boot_dir, state, prepare, verify_volume, restore)')
    compile(source,'eMMC recovery controller','exec')
    return source
