"""Public source inventory for the consolidated image, never installed state.

External backup mounts are commissioning templates: no owner's disk UUID or
archive is an image input, and an unknown attached disk is never auto-mounted.
"""
from pathlib import Path
import hashlib
import json
from assemble_scenes import assemble


def inventory():
    mapping = {}
    for name in ('app.py', 'db.py', 'weather.py', 'frame_status.py', 'frameos_control.py', 'diagnostics.py', 'storage_status.py', 'backup_panel.py', 'backup_status.py',
                 'tailscale_control.py','tailnet_wsgi.py','remote_support.py','qr_image.py',
                 'vendor/__init__.py','vendor/qrcodegen.py','vendor/PROVENANCE.json'):
        mapping['srv/frameos/steve5150/app/steve5150/'+name] = 'steve5150/'+name
    for name in ('static/steve5150.js', 'static/steve5150.css', 'static/storage-charts.js', 'templates/index.html'):
        mapping['srv/frameos/steve5150/app/steve5150/'+name] = 'steve5150/'+name
    mapping['usr/share/steve-remote-setup/install-steve-remote-support.py'] = 'scripts/install-steve-remote-support.py'
    for name in ('steve-backup.py', 'steve-backup-helpers.py', 'steve-touch-wake.py', 'steve-touch-schedule.py'):
        mapping['usr/local/libexec/'+name] = 'admin/'+name
    mapping['usr/local/libexec/steve-display-management/touch_wake.py'] = 'steve5150/touch_wake.py'
    for name in ('steve-touch-wake.service', 'steve-touch-wake.path'):
        mapping['etc/systemd/system/'+name] = 'admin/'+name
    mapping['etc/systemd/system/steve-display-schedule.service.d/steve-touch-schedule.conf'] = 'admin/steve-touch-schedule.conf'
    for name in ('settings_store.py', 'reset_control.py', 'backup_export.py'):
        mapping['usr/local/libexec/steve-network-recovery/'+name] = 'network-recovery/'+name
    for target, source in (('chooser-recovery.py', 'chooser.py'), ('wifi-recovery-launcher.py', 'wifi_launcher.py'),
                           ('reset_client.py', 'reset_client.py'), ('recovery_network.py', 'recovery_network.py')):
        mapping['usr/local/libexec/steve-wifi-pilot/'+target] = 'network-recovery/'+source
    for name in ('steve-network-reset.service', 'steve-network-reset-boot.service'):
        mapping['etc/systemd/system/'+name] = 'network-recovery/'+name
    mapping['etc/systemd/system/steve-wifi-session.service.d/steve-network-recovery.conf'] = 'network-recovery/wifi-recovery.conf'
    for name in ('NetworkManager', 'networking', 'wpa_supplicant'):
        mapping['etc/systemd/system/'+name+'.service.d/steve-network-reset.conf'] = 'network-recovery/network-reset-guard.conf'
    mapping['etc/systemd/system/steve5150-caddy.service'] = 'deploy/steve5150/steve5150-caddy.service'
    mapping['etc/systemd/system/steve5150-app.service'] = 'deploy/steve5150/steve5150-app.service'
    mapping['usr/local/libexec/steve-weather-refresh.py'] = 'scripts/refresh-steve-weather.py'
    for name in ('steve-weather-refresh.service','steve-weather-refresh.timer'):
        mapping['etc/systemd/system/'+name] = 'deploy/steve5150/'+name
    mapping['usr/local/libexec/steve-wifi-pilot/wifi_request.py'] = 'network-pilot/wifi-button-request.py'
    mapping['usr/local/libexec/steve-wifi-pilot/consume_wifi_request.py'] = 'network-pilot/consume_wifi_request.py'
    mapping['etc/systemd/system/steve-wifi-button.service'] = 'network-pilot/steve-wifi-button.service'
    # Exact production W144 inventory, rather than temporary test/probe files.
    portal = ('renderer.py', 'browser_policy.py', 'proxy_transport.py', 'browser_bridge.py',
              'display_sandbox.py', 'display_exec.py', 'physical_guard.py', 'physical_probe.py',
              'controller_lease.py', 'selected_session.py', 'kernel_addresses.py', 'wifi_dns.py',
              'broker_server.py', 'broker_main.py', 'broker_entry.py', 'stable_manager.py',
              'handoff_state.py', 'native_controller.py', 'page_session.py', 'session_display.py',
              'session_supervisor.py', 'portal_flow.py')
    for name in portal:
        mapping['usr/local/libexec/steve-network-portal/'+name] = 'network-portal/'+name
    for name in ('network_transaction.py', 'idle_timer.py', 'display_ready.py'):
        mapping['usr/local/libexec/steve-network-portal/'+name] = 'network-pilot/'+name
    for name in ('chooser.py', 'recovery_network.py', 'reset_client.py'):
        mapping['usr/local/libexec/steve-network-portal/'+name] = 'network-recovery/'+name
    for target, source in (('steve-portal-broker.service', 'steve-portal-broker.service'),
                           ('steve-portal-broker.socket', 'steve-portal-broker.socket'),
                           ('steve-wifi-session.service.d/zz-steve-portal.conf', 'portal-session.conf')):
        mapping['etc/systemd/system/'+target] = 'network-portal/'+source
    mapping['usr/lib/NetworkManager/conf.d/20-steve-portal-connectivity.conf'] = 'network-portal/portal-connectivity.conf'
    for name in ('firstboot_files.py', 'firstboot_plan.py', 'firstboot_consumer.py', 'commission_network.py',
                 'bootstrap_config.py', 'setup_intake.py', 'identity_recovery.py', 'identity_export.py'):
        mapping['usr/lib/steve-firstboot/'+name] = 'image/'+name
    for name in ('steve-network-commission.service', 'steve-network-commission.timer'):
        mapping['etc/systemd/system/'+name] = 'image/'+name
    for name in ('mnt-frameos.mount', 'srv-frameos-steve5150-backups.mount', 'steve-backup.service',
                 'README.md'):
        mapping['usr/share/steve-backup-setup/'+name] = 'admin/backup-external/'+name
    mapping['usr/share/steve-backup-setup/install-template.py'] = 'admin/backup-external/commission-v2-template.py'
    mapping['usr/share/steve-backup-setup/first-backup-template.py'] = 'admin/backup-external/first-v2-template.py'
    mapping['usr/share/steve-backup-setup/installer.py'] = 'network-upload/installer.py'
    for name in ('steve-backup-storage-guard.py', 'steve-backup-helpers.service', 'steve-backup.timer'):
        mapping['usr/share/steve-backup-setup/'+name] = 'admin/'+name
    mapping['srv/frameos/tools/heif-convert'] = 'admin/heif-converter/heif-convert'
    mapping['usr/lib/steve-firstboot/heif-components.json'] = 'image/heif-components.json'
    # On-demand phone upload controller: socket activation alone never starts AP.
    import importlib.util
    spec=importlib.util.spec_from_file_location('steve_upload_inventory',Path(__file__).resolve().parents[1]/'network-upload'/'inventory.py')
    upload=importlib.util.module_from_spec(spec);spec.loader.exec_module(upload)
    mapping.update(upload.source_map())
    spec=importlib.util.spec_from_file_location('steve_backup_inventory',Path(__file__).resolve().parents[1]/'backup-management'/'inventory.py')
    backup=importlib.util.module_from_spec(spec);spec.loader.exec_module(backup)
    mapping.update(backup.source_map())
    mapping.update(backup.dependencies())
    spec=importlib.util.spec_from_file_location('steve_tailnet_inventory',Path(__file__).resolve().parents[1]/'tailscale-management'/'inventory.py')
    tailnet=importlib.util.module_from_spec(spec);spec.loader.exec_module(tailnet)
    mapping.update(tailnet.source_map())
    spec=importlib.util.spec_from_file_location('steve_codex_inventory',Path(__file__).resolve().parents[1]/'codex-cli'/'inventory.py')
    codex=importlib.util.module_from_spec(spec);spec.loader.exec_module(codex)
    mapping.update(codex.source_map())
    return mapping


def payload(source, commit):
    if len(commit) != 40 or any(c not in '0123456789abcdef' for c in commit):
        raise ValueError('exact-committed-source-required')
    source = Path(source)
    result = {target: (source/name).read_bytes() for target, name in inventory().items()}
    from terminal_assets import artifacts as terminal_artifacts
    result.update(terminal_artifacts(source))
    import importlib.util
    spec=importlib.util.spec_from_file_location('steve_backup_payload',source/'backup-management/inventory.py')
    backup=importlib.util.module_from_spec(spec);spec.loader.exec_module(backup)
    result.update(backup.payload(source))
    spec=importlib.util.spec_from_file_location('steve_tailnet_payload',source/'tailscale-management/inventory.py')
    tailnet=importlib.util.module_from_spec(spec);spec.loader.exec_module(tailnet)
    result.update(tailnet.payload(source))
    renderers = ('renderer.py', 'browser_policy.py', 'proxy_transport.py', 'browser_bridge.py')
    result['usr/local/libexec/steve-network-portal/renderer-files.json'] = (json.dumps({
        'schema': 1, 'source': commit,
        'files': {name: hashlib.sha256(result['usr/local/libexec/steve-network-portal/'+name]).hexdigest()
                  for name in renderers}}, sort_keys=True)+'\n').encode()
    result['usr/lib/steve-firstboot/scenes-template.json'] = assemble(source/'scenes')
    result['usr/lib/steve-firstboot/current-features.json'] = (json.dumps({
        'schema': 1, 'sourceCommit': commit, 'temporaryTouchWake': True,
        'networkResetRequiresVerifiedInitialWifi': True, 'publicSigninIncluded': True,
        'realCaptivePortalHardwareAcceptance': True,
        'portalAcceptanceScope': 'openNDS 10.3.1 built-in mode1 on live Steve; new image untested',
        'backupStorageRequiresOwnerCommissioning': True, 'ownerDataIncluded': False,
        'touchscreenBackupRestoreIncluded': True, 'backupDriveAutoSelection': False,
        'nightlyBackupRequiresFirstVerifiedSnapshot': True,
        'nativeStorageChartsIncluded': True,
        'ownerManagedTailscaleIncluded': True, 'tailnetAccountIncluded': False,
        'codexCliIncluded': True, 'codexCliAccountIncluded': False,
        'codexCliVersion': '0.163.0', 'codexCliServiceEnabled': False,
        'remoteHardwareAcceptance': False,
        'isolatedHeifDecoderIncluded': True, 'nativeStatusIncluded': True,
        'pairingInvitationAndCredentialAtomic': True})+'\n').encode()
    return result
