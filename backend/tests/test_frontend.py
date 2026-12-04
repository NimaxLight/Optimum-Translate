from test_api import api

def test_frontend(api):
    r=api.get('/',follow_redirects=False)
    assert r.status_code==307 and r.headers['location']=='/ui/'
    r=api.get('/ui/')
    assert r.status_code==200 and 'Optimum Translate' in r.text and "script-src 'self'" in r.headers['content-security-policy']
    assert r.headers['cache-control']=='no-store'
    assert 'ni server' not in r.text.lower()
    for name in ('app.js','style.css','logo.svg'):
        assert api.get('/ui/'+name).status_code==200
    assert api.get('/ui/main.py').status_code==404
    assert api.get('/ui/%2e%2e/main.py').status_code==404
    assert api.get('/api/v1/health').json()['version']=='0.6.0-rc.1'
