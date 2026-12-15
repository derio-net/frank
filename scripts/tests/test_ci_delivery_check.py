"""Injected semantic forge clients, not purported captures of private APIs."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import types

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / 'apps/tekton/manifests/ci-delivery-check.yaml'
NOW = datetime(2026, 10, 14, tzinfo=timezone.utc)
REPO = 'agentic-stoa/hum'
API_SHA = '0123456789abcdef' * 2 + '01234567'


@pytest.fixture
def checker():
    cm = next(yaml.safe_load_all(MANIFEST.read_text()))
    module = types.ModuleType('delivery')
    exec(compile(cm['data']['check.py'], str(MANIFEST), 'exec'), module.__dict__)
    return module


class Forge:
    def __init__(self):
        self.refs = {'main': 'head', 'sync-pr-7': 'pr'}
        self.prs = [(7, 'pr')]
        self.age = timedelta(hours=1)
        self.source = []
        self.dest = []
        self.calls = []
        self.commits = {'head', 'pr'}
        self.default = 'main'
        self.spent = set()
        self.scheduled_urls = set()

    def scheduled(self, repo, target_url):
        return target_url in self.scheduled_urls

    def quota_spent(self, repo, sha, context):
        self.calls.append(('quota', repo, sha, context))
        return context in self.spent

    def default_branch(self, repo):
        return self.default

    def repo(self, repo):
        self.calls.append(('repo', repo))

    def head(self, repo):
        return 'head', NOW - self.age

    def pulls(self, repo):
        return self.prs

    def commit_time(self, repo, sha):
        return NOW - self.age

    def branch(self, repo, ref):
        return self.refs.get(ref)

    def commit_exists(self, repo, sha):
        self.calls.append(('commit', repo, sha))
        return sha in self.commits

    def statuses(self, forge, repo, sha):
        self.calls.append((forge, repo, sha))
        return self.source if forge == 'gitea' else self.dest


def status(context='build', state='success', age=20, id=1, **kw):
    return dict(context=context, state=state, created_at=(NOW-timedelta(minutes=age)).isoformat(),
                id=id, description='done', target_url='https://ci/run', **kw)


def gitea_api_status(**kwargs):
    """Schema-shaped test input from the authorized live-read handoff.

    Not a raw capture: values are test examples; creator/API URLs are redacted.
    Gitea's observed list uses `status`, not GitHub/webhook `state`.
    """
    item = status(**kwargs)
    item['status'] = item.pop('state')
    item.update(creator={'login':'redacted'}, url='https://redacted.invalid/status',
                updated_at=item['created_at'])
    return item


def one_page(items):
    """A forge answering the combined /status endpoint: one page, then empty."""
    return lambda forge, repo, path: {'statuses': items if path.endswith('page=1') else None}


def check(c, f, repo=REPO):
    return c.check(f, [repo], [repo] if repo == REPO else [], NOW)


@pytest.mark.parametrize('have,age,count', [('head',60,0), (None,60,1), ('old',60,1), (None,29,0), (None,30,1)])
def test_mirror_grace_and_missing(checker, have, age, count):
    f = Forge(); f.refs['main'] = have; f.age = timedelta(minutes=age)
    assert check(checker, f)['counts'][REPO]['mirror'] == count


def test_pr_drift_and_recovery(checker):
    f = Forge(); del f.refs['sync-pr-7']
    assert check(checker, f)['counts'][REPO]['mirror'] == 1
    f.refs['sync-pr-7'] = 'pr'
    assert check(checker, f)['counts'][REPO] == {'mirror': 0, 'status': 0}


@pytest.mark.parametrize('state,description', [('success','done'), ('skipped','Gitea: skipped'), ('warning','Gitea: warning')])
def test_bridge_mapping_exact_sha_latest_and_recovery(checker, state, description):
    f = Forge(); f.prs = [(7,'head')]; f.refs['sync-pr-7'] = 'head'
    f.source = [status(state=state), status(state='pending',age=30,id=2), status(context='tektonfoo')]
    assert check(checker, f)['counts'][REPO]['status'] == 1
    f.dest = [status(context='gitea-actions/build',state='success')]
    f.dest[0]['description'] = description
    assert check(checker, f)['counts'][REPO]['status'] == 0
    assert f.calls.count(('gitea',REPO,'head')) == 2  # once per invocation, not per ref


@pytest.mark.parametrize('field,value', [('state','pending'), ('description','old'), ('target_url','https://old')])
def test_stale_forwarding(checker, field, value):
    f = Forge(); f.prs = []; f.source = [status()]; f.dest = [status(context='gitea-actions/build')]
    f.dest[0][field] = value
    assert check(checker, f)['counts'][REPO]['status'] == 1
    f.source[0]['created_at'] = (NOW-timedelta(minutes=9)).isoformat()
    assert check(checker, f)['counts'][REPO]['status'] == 0


def test_no_status_inference_on_unmirrored_commit_or_other_org(checker):
    f = Forge(); f.refs = {}; f.commits = set(); f.source = [status()]
    assert check(checker,f)['counts'][REPO]['status'] == 0

    assert not any(call[0] == 'gitea' for call in f.calls)
    f = Forge(); check(checker,f,'someone-else/repo')
    assert not any(call[0] == 'gitea' for call in f.calls)


@pytest.mark.parametrize('repo', ['derio-net/willikins', 'derio-homelab/proxmox-cluster', 'derio-homelab/kid-laptops'])
def test_forwarded_statuses_are_checked_for_every_org_in_the_token_map(checker, repo):
    assert set(checker.TOKEN_FILES) == {'agentic-stoa', 'derio-homelab', 'derio-net'}
    f = Forge(); f.prs = []; f.source = [status()]
    result = check(checker, f, repo)
    assert ('gitea', repo, 'head') in f.calls
    assert result['counts'][repo]['status'] == 1
    f.dest = [status(context='gitea-actions/build')]
    assert check(checker, f, repo)['counts'][repo]['status'] == 0


def test_manifest_lists_and_derio_net_token_mount():
    docs = list(yaml.safe_load_all(MANIFEST.read_text()))
    pod = docs[1]['spec']['jobTemplate']['spec']['template']['spec']
    env = {v['name']: v.get('value') for v in pod['containers'][0]['env']}
    for repo in ('derio-net/willikins', 'derio-net/runs-fr', 'derio-homelab/homelab', 'derio-homelab/ansible-pihole'):
        assert repo in env['MAIN_REPOS'].split() and repo in env['PR_REPOS'].split()
    assert 'derio-homelab/kid-laptops' in env['MAIN_REPOS'].split()
    assert 'derio-homelab/kid-laptops' in env['PR_REPOS'].split()
    net = next(v for v in pod['volumes'] if v['name'] == 'net')
    assert net['secret']['secretName'] == 'derio-net-github-mirror' and net['secret']['optional'] is True
    mounts = {m['name']: m['mountPath'] for m in pod['containers'][0]['volumeMounts']}
    assert mounts['net'] == '/tokens/net'
    assert "'derio-net': '/tokens/net/token'" in docs[0]['data']['check.py']


def test_status_delivery_checked_on_readable_commit_despite_branch_drift(checker):
    f = Forge(); f.prs = [(7, 'head')]; f.refs = {'main':'other'}
    f.age = timedelta(minutes=20); f.source = [status(age=15)]
    result = check(checker, f)
    assert result['counts'][REPO] == {'mirror':0, 'status':1}
    assert result['errors'][REPO] == 0
    assert f.calls.count(('commit', REPO, 'head')) == 1
    assert f.calls.count(('gitea', REPO, 'head')) == 1
    f.dest = [status(context='gitea-actions/build', age=14)]
    assert check(checker, f)['counts'][REPO]['status'] == 0
    f.commits = set()
    assert check(checker, f)['counts'][REPO]['status'] == 0


@pytest.mark.parametrize('code,expected', [(404,False), (401,None), (403,None), (500,None)])
def test_commit_readability_distinguishes_absence_from_failed_reads(checker, code, expected):
    calls = []
    def request(forge, repo, path):
        calls.append(path)
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        raise checker.urllib.error.HTTPError(path,code,'private-response',{},None)
    api = checker.API({}, request=request)
    if expected is False:
        assert api.commit_exists(REPO,'a'*40) is False
    else:
        with pytest.raises(checker.urllib.error.HTTPError): api.commit_exists(REPO,'a'*40)
    assert calls == [f'/repos/{REPO}', f'/repos/{REPO}/git/commits/'+ 'a'*40]


def test_commit_readability_verifies_repository_and_sha(checker):
    def missing_repo(*args):
        raise checker.urllib.error.HTTPError('private',404,'private',{},None)
    api = checker.API({}, request=missing_repo)
    with pytest.raises(checker.urllib.error.HTTPError): api.commit_exists(REPO,'a'*40)
    for sha in ('a'*40, 'b'*40):
        api = checker.API({}, request=lambda forge,repo,path:
                          {'full_name':repo,'default_branch':'main'} if path == f'/repos/{repo}' else {'sha':sha})
        if sha == 'a'*40:
            assert api.commit_exists(REPO,sha) is True
        else:
            with pytest.raises(ValueError): api.commit_exists(REPO,'a'*40)


def test_description_limit(checker):
    f = Forge(); f.prs = []; f.source = [status()]; f.source[0]['description'] = 'x'*180
    f.dest = [status(context='gitea-actions/build')]; f.dest[0]['description'] = 'x'*140
    assert check(checker,f)['counts'][REPO]['status'] == 0
    f.dest[0]['description'] = 'x'*180
    assert check(checker,f)['counts'][REPO]['status'] == 0


def test_destination_latest_is_not_api_order(checker):
    f = Forge(); f.prs = []; f.source = [status()]
    f.dest = [status(context='gitea-actions/build',state='pending',age=15),
              status(context='gitea-actions/build',age=30,id=2)]
    assert check(checker,f)['counts'][REPO]['status'] == 1
    f.dest.reverse()
    assert check(checker,f)['counts'][REPO]['status'] == 1
    f.dest.append(status(context='gitea-actions/build',age=15,id=3))
    assert check(checker,f)['counts'][REPO]['status'] == 0


def test_github_context_identity_is_case_insensitive(checker):
    f = Forge(); f.prs = []; f.source = [status(context='Build')]
    f.dest = [status(context='gitea-actions/Build', age=19),
              status(context='gitea-actions/build', state='failure', age=15)]
    assert check(checker, f)['counts'][REPO]['status'] == 1
    f.dest = [status(context='GITEA-ACTIONS/BUILD', age=19)]
    assert check(checker, f)['counts'][REPO]['status'] == 0


def test_source_context_collisions_follow_latest_forwarded_identity(checker):
    f = Forge(); f.prs = []
    f.source = [status(context='Build', state='failure', age=25),
                status(context='build', age=20)]
    f.dest = [status(context='GITEA-ACTIONS/BUILD', age=19)]
    assert check(checker, f)['counts'][REPO]['status'] == 0
    f.dest = []
    assert check(checker, f)['counts'][REPO]['status'] == 1
    f.source.reverse()
    assert check(checker, f)['counts'][REPO]['status'] == 1
    f.source.append(status(context='BUILD', state='pending', age=5))
    assert check(checker, f)['counts'][REPO]['status'] == 0
    # Gitea filter remains case-sensitive even though GitHub identity is not.
    f.source = [status(context='tektonBuild'), status(context='TektonBuild')]
    assert check(checker, f)['counts'][REPO]['status'] == 1


def test_coverage_and_security():
    docs = list(yaml.safe_load_all(MANIFEST.read_text()))
    pod = docs[1]['spec']['jobTemplate']['spec']['template']['spec']
    reconcile = list(yaml.safe_load_all((ROOT/'apps/tekton/manifests/mirror-reconcile.yaml').read_text()))[1]
    env = {v['name']:v.get('value') for v in pod['containers'][0]['env']}
    baseline = reconcile['spec']['jobTemplate']['spec']['template']['spec']['initContainers'][0]['env']
    for e in baseline:
        if e['name'] in ('MAIN_REPOS','PR_REPOS'):
            assert set(env[e['name']].split()) == set(e['value'].split())
    assert pod['automountServiceAccountToken'] is False
    assert pod['securityContext']['runAsNonRoot'] is True
    assert docs[1]['spec']['schedule'] == '*/5 * * * *'
    assert not any('persistentVolumeClaim' in v for v in pod['volumes'])


# pages() now serves only the PR list; statuses go through combined() below.
@pytest.mark.parametrize('forge,endpoint', [('github','pulls?state=open')])
def test_pagination_all_pages(checker, forge, endpoint):
    calls = []
    def request(f, repo, path):
        calls.append(path)
        return [dict(n=i) for i in range(100)] if path.endswith('page=1') else ([{'n':100}] if path.endswith('page=2') else [])
    api = checker.API({}, request=request)
    assert len(api.pages(forge,REPO,f'/repos/{REPO}/{endpoint}')) == 101
    assert len(calls) == 3


@pytest.mark.parametrize('data', [{}, None, 'secret-token', [{'bad':'shape'}]])
def test_malformed_api_results(checker, data):
    api = checker.API({},request=lambda *args: data)
    with pytest.raises((ValueError, KeyError, TypeError)):
        api.pulls(REPO)


def test_pagination_exhaustion_and_deadline(checker):
    api = checker.API({},request=lambda *args: [{}]*100)
    with pytest.raises(ValueError):
        api.pages('github',REPO,f'/repos/{REPO}/pulls?state=open')
    api.deadline = 0
    with pytest.raises(TimeoutError):
        api.get('github',REPO,'/anything')


def test_partial_page_failure_is_not_success_and_calls_are_cached(checker):
    calls = []
    def request(forge,repo,path):
        calls.append(path)
        if path.endswith('page=2'):
            raise OSError('secret-token')
        return [{'number':7,'head':{'sha':API_SHA}}]
    api = checker.API({}, request=request)
    with pytest.raises(OSError): api.pulls(REPO)
    with pytest.raises(OSError): api.pulls(REPO)
    assert sum(p.endswith('page=1') for p in calls) == 1


def test_api_adapters_gitea_branch_id_and_status_path(checker):
    calls = []
    def request(forge,repo,path):
        calls.append((forge,path))
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        if '/branches/' in path: return {'commit':{'id':API_SHA}}
        return {'statuses': [gitea_api_status()] if path.endswith('page=1') else None}
    api = checker.API({},request=request)
    assert api.branch(REPO,'main') == API_SHA
    assert checker.latest(api.statuses('gitea',REPO,API_SHA))['build']['state'] == 'success'
    assert any(f'/commits/{API_SHA}/status?' in path for forge,path in calls)
    assert not any('/statuses' in path for forge,path in calls)
    api.repo(REPO)
    assert calls.count(('gitea',f'/repos/{REPO}')) == 1


@pytest.mark.parametrize('state', ['pending','success','error','failure','skipped','warning'])
def test_gitea_status_adapter_normalizes_observed_api_schema(checker, state):
    raw = gitea_api_status(state=state)
    api = checker.API({}, request=one_page([raw]))
    normalized, = api.statuses('gitea',REPO,API_SHA)
    assert normalized['state'] == state
    assert checker.latest([normalized])['build']['state'] == state
    assert 'state' not in raw  # do not mutate cached API responses


@pytest.mark.parametrize('invalid', [None, '', 'unknown', 1, {}, ['success']])
def test_gitea_status_adapter_rejects_invalid_status(checker, invalid):
    raw = gitea_api_status(); raw['status'] = invalid
    # A stray state field must not silently override malformed Gitea data.
    raw['state'] = 'success'
    api = checker.API({}, request=one_page([raw]))
    with pytest.raises(ValueError): api.statuses('gitea',REPO,API_SHA)


def test_gitea_status_adapter_requires_status_and_github_remains_unchanged(checker):
    raw = status()
    api = checker.API({}, request=one_page([raw]))
    with pytest.raises(ValueError): api.statuses('gitea',REPO,API_SHA)
    assert api.statuses('github',REPO,API_SHA) == [raw]
    assert checker.latest(api.statuses('github',REPO,API_SHA))['build']['state'] == 'success'


def test_live_shaped_nonempty_gitea_history_does_not_blind_checker(checker):
    def request(forge,repo,path):
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        if '/branches/' in path:
            return {'commit':{'id':API_SHA, 'sha':API_SHA,
                              'commit':{'committer':{'date':NOW.isoformat()}}}}
        if '/git/commits/' in path: return {'sha':API_SHA}
        if path.endswith('page=1'):
            return {'statuses': [gitea_api_status()] if forge == 'gitea' else [status(context='gitea-actions/build')]}
        return {'statuses': None if forge == 'gitea' else []}
    result = checker.check(checker.API({},request=request),[REPO],[],NOW)
    assert result['errors'][REPO] == 0
    assert result['counts'][REPO] == {'mirror':0,'status':0}


def test_live_relative_gitea_target_matches_delivered_absolute_url(checker, monkeypatch):
    """#870: observed API URL pair; other fields are synthetic fixture data."""
    repo = 'agentic-stoa/cnc-fr'
    monkeypatch.setenv('GITEA_WEB_URL', 'http://192.168.55.209:3000/')
    source = gitea_api_status()
    source['target_url'] = '/agentic-stoa/cnc-fr/actions/runs/3939/jobs/0'
    destination = status(context='gitea-actions/build')
    destination['target_url'] = 'http://192.168.55.209:3000/agentic-stoa/cnc-fr/actions/runs/3939/jobs/0'

    def request(forge, repo, path):
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        if '/branches/' in path:
            return {'commit':{'id':API_SHA, 'sha':API_SHA,
                              'commit':{'committer':{'date':NOW.isoformat()}}}}
        if '/git/commits/' in path: return {'sha':API_SHA}
        if '/statuses?' in path: return []  # history, read after a mismatch
        if '/actions/tasks?' in path: return {'workflow_runs': []}
        if path.endswith('page=1'):
            return {'statuses': [source] if forge == 'gitea' else [destination]}
        return {'statuses': None if forge == 'gitea' else []}

    api = checker.API({}, request=request)
    result = checker.check(api, [repo], [], NOW)
    assert result['errors'][repo] == 0
    assert result['counts'][repo] == {'mirror':0, 'status':0}
    assert source['target_url'] == '/agentic-stoa/cnc-fr/actions/runs/3939/jobs/0'

    destination['target_url'] = 'http://192.168.55.209:3000/agentic-stoa/cnc-fr/actions/runs/3940/jobs/0'
    assert checker.check(api, [repo], [], NOW)['counts'][repo]['status'] == 1


@pytest.mark.parametrize('source_url,destination_url,count', [
    ('actions/run/1?job=2#log', 'https://forge.example.invalid/gitea/actions/run/1?job=2#log', 0),
    ('/actions/run/1', 'https://forge.example.invalid/actions/run/1', 0),
    ('/actions/run/1', 'https://wrong.example.invalid/actions/run/1', 1),
    ('/actions/run/1', 'http://forge.example.invalid/actions/run/1', 1),
    ('/actions/run/1?job=2', 'https://forge.example.invalid/actions/run/1?job=3', 1),
    ('/actions/run/1#log', 'https://forge.example.invalid/actions/run/1#other', 1),
    ('https://external.example.invalid/run/1', 'https://external.example.invalid/run/1', 0),
    ('', '', 0),
    (None, None, 0),
    ('', 'https://forge.example.invalid/gitea/', 1),
])
def test_gitea_target_resolution_preserves_delivery_identity(checker, monkeypatch,
                                                             source_url, destination_url, count):
    monkeypatch.setenv('GITEA_WEB_URL', 'https://forge.example.invalid/gitea/')
    raw = gitea_api_status(); raw['target_url'] = source_url
    api = checker.API({}, request=one_page([raw]))
    f = Forge(); f.prs = []
    f.source = api.statuses('gitea', REPO, API_SHA)
    f.dest = [status(context='gitea-actions/build')]; f.dest[0]['target_url'] = destination_url
    assert check(checker, f)['counts'][REPO]['status'] == count
    assert raw['target_url'] == source_url


@pytest.mark.parametrize('root', ['', '/relative/', 'ftp://forge.example.invalid/'])
def test_relative_gitea_target_requires_usable_web_root(checker, monkeypatch, root):
    monkeypatch.setenv('GITEA_WEB_URL', root)
    raw = gitea_api_status(); raw['target_url'] = '/actions/run/1'
    api = checker.API({}, request=one_page([raw]))
    with pytest.raises(ValueError): api.statuses('gitea', REPO, API_SHA)


def test_deployed_web_root_matches_gitea_generated_status_links(checker, monkeypatch):
    pod = list(yaml.safe_load_all(MANIFEST.read_text()))[1]['spec']['jobTemplate']['spec']['template']['spec']
    env = {v['name']:v.get('value') for v in pod['containers'][0]['env']}
    monkeypatch.setenv('GITEA_WEB_URL', env.get('GITEA_WEB_URL', ''))
    gitea = yaml.safe_load((ROOT/'apps/gitea/values.yaml').read_text())
    expected = gitea['gitea']['config']['server']['ROOT_URL'] + 'actions/run/1'
    raw = gitea_api_status(); raw['target_url'] = 'actions/run/1'
    api = checker.API({}, request=one_page([raw]))
    normalized, = api.statuses('gitea', REPO, API_SHA)
    assert normalized['target_url'] == expected


@pytest.mark.parametrize('sha', ['truncated', 'a'*39, 'a'*41, 'g'*40, 'a'*64, '', None])
def test_invalid_sha_never_certifies_matching_mirror_healthy(checker, sha):
    def request(forge, repo, path):
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        if forge == 'github':
            return {'commit':{'sha':sha, 'commit':{'committer':{'date':NOW.isoformat()}}}}
        if '/branches/' in path: return {'commit':{'id':sha}}
        if '/git/commits/' in path: return {'sha':sha}
        return []
    api = checker.API({}, request=request)
    assert checker.check(api,[REPO],[],NOW)['errors'][REPO] == 1
    with pytest.raises(ValueError): api.branch(REPO, 'main')
    with pytest.raises(ValueError): api.commit_exists(REPO, API_SHA)


def test_valid_full_api_sha_and_invalid_pr_sha(checker):
    def request(forge, repo, path):
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        if '/branches/' in path:
            return {'commit':{'id':API_SHA, 'sha':API_SHA,
                              'commit':{'committer':{'date':NOW.isoformat()}}}}
        if '/git/commits/' in path: return {'sha':API_SHA}
        return {'statuses': None}
    api = checker.API({}, request=request)
    result = checker.check(api,[REPO],[],NOW)
    assert result['errors'][REPO] == 0
    assert result['counts'][REPO] == {'mirror':0,'status':0}
    api = checker.API({}, request=lambda forge,repo,path:
                      [{'number':7,'head':{'sha':'truncated'}}] if path.endswith('page=1') else [])
    with pytest.raises(ValueError): api.pulls(REPO)


def test_malformed_status_fails_check_and_other_repo_still_checked(checker):
    f = Forge(); f.source = [{'context':'broken'}]
    result = checker.check(f,[REPO,'someone-else/other'],[],NOW)
    assert result['errors'][REPO] == 1
    assert result['errors']['someone-else/other'] == 0
    assert checker.finish(result,NOW,send=lambda *a,**kw: None) == 1


def test_pushgateway_scrape_preserves_group_job_label():
    scrape = yaml.safe_load((ROOT/'apps/pushgateway/manifests/vmservicescrape.yaml').read_text())
    assert scrape['spec']['endpoints'][0]['honorLabels'] is True


def test_bridge_description_mapping_contract():
    step = yaml.safe_load((ROOT/'apps/tekton/tasks/github-status-report.yaml').read_text())
    script = step['spec']['args'][0]
    assert 'D=$(json_escape "$DESCRIPTION")' in script


@pytest.mark.parametrize('code', [401,403,404,500])
def test_unreadable_repository_not_missing_branch(checker, code):
    def request(*args):
        raise checker.urllib.error.HTTPError('secret-token',code,'secret-token',{},None)
    api = checker.API({}, request=request)
    result = checker.check(api,[REPO],[],NOW)
    assert result['errors'][REPO] == 1
    assert result['counts'][REPO]['mirror'] == 0
    assert 'secret-token' not in str(result)


def test_verified_repo_missing_branch_and_malformed_head(checker):
    def request(forge,repo,path):
        if path.endswith('/'+repo):
            return {'full_name':repo,'default_branch':'main'}
        raise checker.urllib.error.HTTPError(path,404,'missing',{},None)
    api = checker.API({},request=request)
    assert api.branch(REPO,'main') is None
    api = checker.API({},request=lambda *args: {'commit':{'id':None}})
    with pytest.raises((ValueError, KeyError)):
        api.head(REPO)


def test_token_selection_and_unreadable_tokens(checker, tmp_path, monkeypatch):
    stoa = tmp_path/'stoa'; stoa.write_text('stoa-secret')
    homelab = tmp_path/'homelab'; homelab.write_text('homelab-secret')
    auth = []
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self): return b'{}'
    def urlopen(req, **kwargs):
        auth.append(req.get_header('Authorization')); return Response()
    monkeypatch.setattr(checker.urllib.request,'urlopen',urlopen)
    net = tmp_path/'net'; net.write_text('net-secret')
    api = checker.API({'agentic-stoa':str(stoa),'derio-homelab':str(homelab),'derio-net':str(net)})
    api.http('github',REPO,'/test'); api.http('github','derio-homelab/kid-laptops','/test')
    api.http('github','derio-net/willikins','/test')
    assert auth == ['token stoa-secret','token homelab-secret','token net-secret']
    homelab.unlink()
    with pytest.raises(OSError): api.http('github','derio-homelab/kid-laptops','/test')


def test_partial_failure_snapshot_recovery_replaces_findings(checker):
    f = Forge(); f.refs = {}
    first = check(checker,f)
    def bad(*args): raise ValueError('secret-token')
    f.repo = bad
    failed = check(checker,f)
    assert failed['errors'][REPO] == 1
    assert 'secret-token' not in str(failed)
    f = Forge(); f.prs = []
    recovered = check(checker,f)
    published = []
    checker.publish(first,now=NOW,send=lambda req,**kw: published.append(req))
    checker.publish(failed,now=NOW,send=lambda req,**kw: published.append(req))
    checker.publish(recovered,now=NOW,send=lambda req,**kw: published.append(req))
    assert all(req.method == 'PUT' for req in published)
    assert all(req.full_url.endswith('/metrics/job/ci-delivery-check') for req in published)
    final = published[-1].data.decode()
    assert 'kind="mirror"} 0' in final and 'kind="status"} 0' in final
    assert 'ci_delivery_read_error{repo="agentic-stoa/hum"} 0' in final
    assert 'ci_delivery_last_check_timestamp_seconds' in final
    assert 'sha=' not in final and 'context=' not in final and 'pr=' not in final
    assert 'kind="mirror"} 2' in published[0].data.decode()
    assert 'ci_delivery_read_error{repo="agentic-stoa/hum"} 1' in published[1].data.decode()


def test_push_failure_and_empty_quiet_snapshot(checker):
    snapshot = checker.check(Forge(),[],[],NOW)
    assert checker.render(snapshot,NOW).strip().endswith(str(int(NOW.timestamp())))
    def failed(*args,**kw): raise OSError('private-response')
    assert checker.finish(snapshot,NOW,send=failed) == 1
    assert checker.finish(snapshot,NOW,send=lambda *a,**kw: None) == 0


def test_pulls_ignores_fork_prs(checker):
    def request(forge, repo, path):
        if not path.endswith('page=1'):
            return []
        return [
            {'number': 1, 'head': {'sha': API_SHA, 'repo': {'full_name': REPO}}},
            {'number': 2, 'head': {'sha': API_SHA, 'repo': {'full_name': 'evil/hum'}}},
            {'number': 3, 'head': {'sha': API_SHA, 'repo': None}},
        ]
    api = checker.API({}, request=request)
    assert api.pulls(REPO) == [(1, API_SHA)]


def test_every_org_token_volume_is_optional():
    docs = list(yaml.safe_load_all(MANIFEST.read_text()))
    vols = {v['name']: v for v in docs[1]['spec']['jobTemplate']['spec']['template']['spec']['volumes']}
    for name in ('stoa', 'homelab', 'net'):
        assert vols[name]['secret']['optional'] is True, name
    assert 'optional' not in vols['gitea']['secret']


def test_mirror_is_compared_on_the_default_branch_not_on_main(checker):
    # derio-homelab/ansible-pihole's default branch is `picl`; `main` never existed there.
    f = Forge(); f.default = 'picl'; f.refs = {'picl': 'head'}; f.prs = []
    assert check(checker, f)['counts'][REPO]['mirror'] == 0
    f.refs = {'main': 'head'}  # a stale `main` must not satisfy the check
    assert check(checker, f)['counts'][REPO]['mirror'] == 1


def test_api_resolves_the_default_branch_before_reading_its_head(checker):
    calls = []
    def request(forge, repo, path):
        calls.append((forge, path))
        if path == f'/repos/{repo}': return {'default_branch': 'picl', 'full_name': repo}
        if path == f'/repos/{repo}/branches/picl':
            return {'commit': {'sha': API_SHA, 'commit': {'committer': {'date': '2026-10-14T00:00:00Z'}}}}
        raise AssertionError(path)
    api = checker.API({}, request=request)
    assert api.default_branch(REPO) == 'picl'
    assert api.head(REPO)[0] == API_SHA
    assert not any(path.endswith('/branches/main') for _, path in calls)


@pytest.mark.parametrize('bad', [None, '', 7, 'a b', '../x'])
def test_malformed_default_branch_is_an_error(checker, bad):
    api = checker.API({}, request=lambda forge, repo, path: {'default_branch': bad})
    with pytest.raises(ValueError): api.default_branch(REPO)


def test_read_error_diagnostic_names_the_http_status_but_no_forge_text(checker):
    import urllib.error
    f = Forge()
    def boom(repo): raise urllib.error.HTTPError('http://x', 404, 'secret-body', {}, None)
    f.repo = boom
    snap = check(checker, f)
    assert snap['diagnostics'] == [f'{REPO} read-error 404']
    f.repo = lambda repo: (_ for _ in ()).throw(TimeoutError('token abc'))
    assert check(checker, f)['diagnostics'] == [f'{REPO} read-error TimeoutError']


def test_status_history_beyond_the_page_cap_does_not_blind_checker(checker):
    """kid-laptops 2026-12-11: a scheduled workflow on an idle default branch
    appends a pending+success pair to the SAME head every run, so the full
    /statuses history outgrew pages() 20-page cap (Gitea serves 50 per page)
    and every run read-errored. Only the latest status per context matters,
    which is exactly what the combined /status endpoint returns."""
    def request(forge, repo, path):
        if path == f'/repos/{repo}': return {'full_name':repo,'default_branch':'main'}
        if '/branches/' in path:
            return {'commit':{'id':API_SHA, 'sha':API_SHA,
                              'commit':{'committer':{'date':NOW.isoformat()}}}}
        if '/git/commits/' in path: return {'sha':API_SHA}
        if '/statuses' in path:  # unbounded history: never an empty page
            return [gitea_api_status(id=i) if forge == 'gitea'
                    else status(context='gitea-actions/build', id=i) for i in range(50)]
        if '/status?' in path:
            if not path.endswith('page=1'):
                return {'statuses': None} if forge == 'gitea' else {'statuses': []}
            latest = gitea_api_status(id=999) if forge == 'gitea' else status(
                context='gitea-actions/build', id=999)
            return {'statuses': [latest]}
        raise AssertionError(path)
    result = checker.check(checker.API({},request=request),[REPO],[],NOW)
    assert result['errors'][REPO] == 0, result['diagnostics']
    assert result['counts'][REPO] == {'mirror':0,'status':0}


@pytest.mark.parametrize('forge,empty', [('gitea', None), ('gitea', []), ('github', [])])
def test_combined_status_pages_until_an_empty_page(checker, forge, empty):
    calls = []
    def request(f, repo, path):
        calls.append(path)
        page = int(path.rsplit('page=', 1)[1])
        if page > 2: return {'statuses': empty}
        item = gitea_api_status(context=f'c{page}', id=page) if forge == 'gitea' else status(
            context=f'c{page}', id=page)
        return {'statuses': [item]}
    api = checker.API({}, request=request)
    got = api.statuses(forge, REPO, API_SHA)
    assert sorted(s['context'] for s in got) == ['c1', 'c2']
    assert all(f'/commits/{API_SHA}/status?' in p for p in calls) and len(calls) == 3


@pytest.mark.parametrize('data', [[], None, 'x', {'statuses': 'x'}, {'statuses': [1]}, {}])
def test_malformed_combined_status_is_an_error(checker, data):
    api = checker.API({}, request=lambda *args: data)
    with pytest.raises(ValueError):
        api.statuses('github', REPO, API_SHA)


def test_combined_status_exhaustion_and_cached_pages(checker):
    api = checker.API({}, request=lambda *args: {'statuses': [{'status': 'success'}]})
    with pytest.raises(ValueError, match='pagination exhausted'):
        api.statuses('github', REPO, API_SHA)
    calls = []
    def request(forge, repo, path):
        calls.append(path)
        return {'statuses': [status()] if path.endswith('page=1') else []}
    api = checker.API({}, request=request)
    assert api.statuses('github', REPO, API_SHA) == api.statuses('github', REPO, API_SHA)
    assert len(calls) == 2  # page 1 + the empty terminator, read once


def test_a_context_github_refuses_forever_is_not_overdue(checker):
    # kid-laptops 2026-12-14: a scheduled workflow on an idle head spent
    # GitHub's per-(sha, context) budget. The bridge tolerates that 422 (#789),
    # so a mismatch there can never clear and must not page.
    f = Forge(); f.prs = []
    f.source = [status(context='silence'), status(context='build', id=2)]
    f.spent = {'gitea-actions/silence'}
    assert check(checker, f)['counts'][REPO]['status'] == 1  # build still counts
    f.spent.add('gitea-actions/build')
    assert check(checker, f)['counts'][REPO]['status'] == 0


def test_delivered_statuses_never_cost_a_history_read(checker):
    f = Forge(); f.prs = []; f.source = [status()]; f.dest = [status(context='gitea-actions/build')]
    assert check(checker, f)['counts'][REPO]['status'] == 0
    assert not [call for call in f.calls if call[0] == 'quota']


def paged_history(contexts):
    """GitHub's /statuses list: 100 per page, then an empty page."""
    def request(forge, repo, path):
        assert forge == 'github' and path.startswith(f'/repos/{repo}/commits/{API_SHA}/statuses?')
        page = int(path.rsplit('page=', 1)[1])
        return [{'context': c} for c in contexts[(page - 1) * 100:page * 100]]
    return request


@pytest.mark.parametrize('contexts,spent', [
    (['gitea-actions/Silence'] * 900, True),
    (['gitea-actions/silence'] * 899, False),
    (['gitea-actions/silence'] * 899 + ['gitea-actions/build'] * 300, False),
    (['gitea-actions/build'] * 300 + ['gitea-actions/silence'] * 900, True),
    ([], False),
])
def test_quota_is_counted_per_context_over_the_whole_history(checker, contexts, spent):
    api = checker.API({}, request=paged_history(contexts))
    assert api.quota_spent(REPO, API_SHA, 'gitea-actions/silence') is spent


def timeout(forge, repo, path):
    raise TimeoutError('read deadline')


@pytest.mark.parametrize('request_', [
    timeout,
    lambda forge, repo, path: {'message': 'nope'},
    lambda forge, repo, path: [{'context': 'gitea-actions/other'}],  # never ends
])
def test_a_history_that_cannot_be_read_is_an_error_never_a_skip(checker, request_):
    f = Forge(); f.prs = []; f.source = [status()]
    f.quota_spent = checker.API({}, request=request_).quota_spent
    result = check(checker, f)
    assert result['errors'][REPO] == 1


def test_the_skip_names_the_commit(checker, capsys):
    f = Forge(); f.prs = []; f.source = [status()]; f.spent = {'gitea-actions/build'}
    check(checker, f)
    assert f'{REPO} status quota spent on head' in capsys.readouterr().err


def test_scheduled_runs_are_not_expected_on_github(checker):
    # The bridge does not forward them (frank#1040).
    f = Forge(); f.prs = []
    f.source = [status(context='silence'), status(context='build', id=2)]
    f.scheduled_urls = {'https://ci/scheduled'}
    f.source[0]['target_url'] = 'https://ci/scheduled'
    assert check(checker, f)['counts'][REPO]['status'] == 1  # build still counts


def test_the_checker_finds_a_scheduled_run_and_never_hides_on_a_failed_lookup(checker):
    url = 'http://192.168.55.209:3000/o/r/actions/runs/7/jobs/0'

    def tasks(forge, repo, path):
        assert forge == 'gitea' and path.startswith(f'/repos/{repo}/actions/tasks?')
        runs = [{'run_number': 7, 'event': 'schedule'}] if path.endswith('page=1') else []
        return {'workflow_runs': runs}

    assert checker.API({}, request=tasks).scheduled(REPO, url) is True
    assert checker.API({}, request=timeout).scheduled(REPO, url) is False
    assert checker.API({}, request=timeout).scheduled(REPO, 'https://elsewhere') is False


def test_the_checker_looks_past_the_first_page_and_stops_for_an_unlisted_run(checker):
    url = 'http://192.168.55.209:3000/o/r/actions/runs/7/jobs/0'
    seen = []

    def tasks(forge, repo, path):
        seen.append(int(path.rsplit('page=', 1)[1]))
        number = {1: 9, 2: 7}.get(seen[-1])
        return {'workflow_runs': [{'run_number': number, 'event': 'schedule'}] if number else []}

    assert checker.API({}, request=tasks).scheduled(REPO, url) is True
    assert seen == [1, 2]
    seen.clear()
    unlisted = url.replace('/7/', '/50/')
    assert checker.API({}, request=tasks).scheduled(REPO, unlisted) is False
    assert seen == [1]
