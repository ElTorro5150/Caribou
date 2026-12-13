"""Owner-confirmed remote upload state machine; effects supplied by a fixed IO."""
from urllib.parse import urlsplit
import subprocess
from policy import (CLI, CONFIRMATIONS, action_command, addresses, confirmed_node,
                    https_origin, incoming_command, login_url, node_id,
                    validate_preferences, validate_serve)


class Controller:
    def __init__(self,io):self.io=io

    def status(self,owner=False):
        result={'installed':True,'state':'unavailable','connected':False,
                'approved':False,'webEnabled':False,'url':None,'addresses':[],
                'canConfirm':False,'canEnable':False,'loginUrl':None}
        try:
            status=self.io.node_status();approval=self.io.approval()
            backend=status.get('BackendState')
            result['addresses']=addresses(status)
            if backend=='NeedsMachineAuth':
                result['state']='device-approval-required';return result
            if backend!='Running':
                result['state']='signing-in' if self.io.login_pending() else ('needs-sign-in' if backend in ('NeedsLogin','NoState','Stopped') else 'disconnected')
                if owner and self.io.login_pending():result['loginUrl']=login_url(status.get('AuthURL'))
                return result
            own=status.get('Self') or {};ident=node_id(own.get('ID'))
            if own.get('Online') is not True:
                result['state']='disconnected';return result
            result['connected']=True
            if not approval or approval.get('nodeId')!=ident:
                result.update(state='confirm-account',canConfirm=True)
                if owner:
                    result['nodeId']=ident
                    # This is owner-only UI data, never a public native status,
                    # diagnostic bundle or source/build input.
                    result['accountLabel']=self.io.account_label(status)
                return result
            result['approved']=True
            try:origin=confirmed_node(status,approval['nodeId'])
            except ValueError:
                result['state']='https-setup-required';return result
            if origin!=approval['origin']:
                result.update(state='confirm-account',canConfirm=True,approved=False)
                if owner:result['nodeId']=ident;result['accountLabel']=self.io.account_label(status)
                return result
            prefs=self.io.preferences();validate_preferences(prefs)
            if approval.get('webEnabled') is True and prefs['shields-up'] is False:
                validate_serve(self.io.serve_configuration(),origin)
                if self.io.remote_ready():
                    result.update(state='connected',webEnabled=True,url=origin,canEnable=False)
                    return result
                result.update(state='web-unavailable',canEnable=True,url=origin);return result
            if approval.get('webEnabled') is False and (prefs['shields-up'] is False or self.io.remote_ready()):
                result.update(state='pause-pending',url=origin);return result
            result.update(state='paused',canEnable=True,url=origin)
            return result
        except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):return result

    def pause(self):
        # Remains available when readiness has failed. Never enable SSH or
        # erase an unrelated owner's Serve configuration to pause uploads.
        approval=self.io.approval()
        if approval:self.io.save_approval({**approval,'webEnabled':False})
        # Closing the private web service is independent of a daemon/CLI error.
        # Its persistent enable marker is removed before the service-stop call.
        try:self.io.stop_remote()
        finally:self.io.command(incoming_command(False))

    def perform(self,payload):
        if not isinstance(payload,dict):raise ValueError('fixed owner request required')
        action=payload.get('action')
        expected={'action','confirmation','nodeId'} if action=='confirm-account' else {'action','confirmation'}
        if set(payload)!=expected:raise ValueError('fixed owner request required')
        confirmations={**CONFIRMATIONS,'begin-login':'Sign in','cancel-login':'Cancel'}
        if action not in confirmations or payload.get('confirmation')!=confirmations[action]:
            raise ValueError('owner confirmation required')
        self.io.verify_code()
        if action=='begin-login':
            self.io.ensure_daemon()
            status=self.io.node_status()
            if status.get('BackendState')=='Running':
                # Existing accounts are not silently signed out/replaced.
                return self.status(owner=True)
            self.io.start_login();return self.status(owner=True)
        if action=='cancel-login':
            self.io.cancel_login();self.pause();return self.status(owner=True)
        if action=='confirm-account':
            status=self.io.node_status()
            if status.get('BackendState')!='Running':raise ValueError('sign in first')
            own=status.get('Self') or {};ident=node_id(own.get('ID'))
            if own.get('Online') is not True:raise ValueError('device is not online')
            if node_id(payload['nodeId'])!=ident:raise ValueError('account changed; confirm again')
            origin=https_origin(own.get('DNSName',''))
            self.io.command(incoming_command(False))
            self.io.stop_remote()
            self.io.save_approval({'schema':1,'nodeId':ident,'origin':origin,'webEnabled':False})
            self.io.cancel_login();return self.status(owner=True)
        if action=='disable-web':
            self.pause();return self.status(owner=True)
        if action=='sign-out':
            approval=self.io.approval()
            self.io.cancel_login();self.pause()
            if approval:self.io.stop_managed_serve(approval['origin'])
            self.io.command(action_command(action,payload['confirmation']))
            self.io.clear_approval();return self.status(owner=True)
        if action=='enable-web':
            approval=self.io.approval()
            if not approval:raise ValueError('confirm the signed-in account first')
            origin=confirmed_node(self.io.node_status(),approval['nodeId'])
            if origin!=approval['origin']:raise ValueError('remote address changed; confirm again')
            validate_preferences(self.io.preferences())
            old=self.io.serve_configuration()
            if old not in (None,{}):validate_serve(old,origin)
            try:
                self.io.install_remote(origin)
                self.io.command(action_command(action,payload['confirmation']))
                validate_serve(self.io.serve_configuration(),origin)
                self.io.command(incoming_command(True))
                validate_preferences(self.io.preferences(),paused=False)
                if confirmed_node(self.io.node_status(),approval['nodeId'])!=origin or not self.io.remote_ready():
                    raise ValueError('remote web startup did not verify')
                self.io.save_approval({**approval,'webEnabled':True})
            except BaseException:
                self.pause();raise
            return self.status(owner=True)
        raise ValueError('fixed owner action required')
