"""Browser checks with a mocked API, including registry extension and empty catalog."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

WEB = Path(__file__).resolve().parents[1] / 'web'
HTML = (WEB / 'index.html').read_text().replace('<script src="./app.js" defer></script>', '').replace('<link rel="stylesheet" href="./style.css">', '').replace('<link rel="icon" href="./logo.svg" type="image/svg+xml">', '')
PAIRS = ['en-ru', 'ru-en']


def engine(id, name, mode, pairs, **extra):
    return dict(id=id, name=name, mode=mode, directions=pairs, configured=True, enabled=True, **extra)


def dictionary(id, name, pairs, reverse=False, **extra):
    return dict(id=id, name=name, directions=pairs, enabled=True, configured=True, reverse_lookup=reverse, **extra)


BASE = dict(languages=[dict(id='en', native_name='English'), dict(id='ru', native_name='Русский')],
            translators=[engine('google', 'Google', 'online', PAIRS), engine('reverso', 'Reverso', 'online', PAIRS),
                         engine('opus-mt', 'OPUS-MT', 'offline', PAIRS, comparison_default=True),
                         engine('nllb-200', 'NLLB-200', 'offline', PAIRS, managed=True),
                         engine('hunyuan-mt', 'Hunyuan MT', 'offline', PAIRS, managed=True)],
            dictionaries=[dictionary('wikdict', 'WikDict', PAIRS, True), dictionary('mueller', 'Мюллер', ['en-ru'])])


def start(browser, catalog, fail=False):
    page = browser.new_page(viewport={'width': 1366, 'height': 900})
    faults = []
    page.on('pageerror', lambda e: faults.append(str(e)))
    page.set_content(HTML)
    page.add_style_tag(content=(WEB / 'style.css').read_text())
    page.evaluate('''({catalog,fail}) => {window.requests=[];let loaded=true;window.fetch=async (path,options)=>{
        const data=options?.body?JSON.parse(options.body):null;let value,status=200;
        if(path.endsWith('/health'))value={version:'0.6.0-rc.1'};
        else if(path.endsWith('/engines')){if(fail)throw Error('offline');value=catalog;}
        else if(path.endsWith('/translate')){requests.push(data);if(data.engine==='google'){status=429;value={detail:{code:'engine_rate_limited'}};}else value={translation:'<img src=x onerror=alert(1)> Привет, мир',elapsed_ms:600,details:data.engine==='deepl'?{transport:'direct',proxy_fallback:true,billed_characters:5}:{},examples:data.engine==='reverso'?[{source:'give up',target:'сдаваться'}]:[]};}
        else if(path.endsWith('/dictionary')){requests.push(data);value={results:data.sources.map(source=>({source,status:'ok',direct:[{translations:['кобы́ла'],sense:'female horse'}],elapsed_ms:10}))};}
        else if(path.endsWith('/unload')){loaded=false;value={state:'unloaded'};}
        else if(path.endsWith('/local-models'))value={busy:false,models:catalog.translators.filter(e=>e.managed).map(e=>({engine:e.id,mode:'on_demand',state:loaded?'loaded':'unloaded',idle_seconds:60}))};
        return new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
    };}''', dict(catalog=catalog, fail=fail))
    page.add_script_tag(content=(WEB / 'app.js').read_text())
    expect(page.locator('#health')).to_have_text('Backend недоступен' if fail else 'Backend доступен')
    return page, faults


def finish(page, faults):
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not faults, faults
    page.close()


def baseline(browser):
    p, faults = start(browser, BASE)
    expect(p.locator('#engine')).to_have_value('opus-mt')
    p.locator('#text').fill('Hello world')
    p.locator('#translate').click()
    expect(p.locator('.result-text')).to_contain_text('Привет, мир')
    assert p.locator('.result-text img').count() == 0
    assert [r['engine'] for r in p.evaluate('requests')] == ['opus-mt']
    p.locator('#compare').check()
    p.locator('input[value=google]').check()
    p.locator('input[value=reverso]').check()
    expect(p.locator('#privacy')).to_contain_text('внешним')
    p.locator('#translate').click()
    expect(p.locator('#progress')).to_have_text('Готово')
    assert len(p.evaluate('requests')) == 4
    expect(p.locator('.error-text')).to_contain_text('лимит')
    expect(p.locator('#examples')).to_be_visible()
    expect(p.locator('#example-list')).to_contain_text('Reverso')
    p.locator('[data-tab=dictionary]').click()
    p.locator('#word').fill('mare')
    p.locator('#lookup').click()
    expect(p.locator('#dict-results')).to_contain_text('кобы́ла')
    p.locator('#dict-direction').select_option('ru-en')
    expect(p.locator('#dict-sources input[value=mueller]')).to_be_disabled()
    p.locator('[data-tab=models]').click()
    expect(p.locator('#unmanaged-models')).to_contain_text('OPUS-MT')
    expect(p.locator('#model-list')).to_contain_text('Загружена')
    p.locator('#model-list button').first.click()
    expect(p.locator('#model-list')).not_to_contain_text('Загружена')
    p.locator('[data-tab=translation]').click()
    finish(p, faults)


def extension(browser):
    catalog = dict(languages=BASE['languages'] + [dict(id='de', native_name='Deutsch'), dict(id='fr', native_name='Français')],
                   translators=BASE['translators'] + [engine('extra-model', 'New model', 'offline', ['en-de']),
                       engine('extra-online', 'Online DE', 'online', ['ru-de']),
                       {**engine('hidden', 'Disabled', 'offline', ['de-fr']), 'enabled': False}],
                   dictionaries=BASE['dictionaries'] + [dictionary('extra-dict', 'Extra dictionary', ['en-de']),
                       dictionary('missing', 'Missing dictionary', ['en-de'], files_present={'en-de': False})])
    p, faults = start(browser, catalog)
    assert p.locator('#source option').all_text_contents() == ['English', 'Русский']
    p.locator('#target').select_option('de')
    expect(p.locator('#engine')).to_have_value('extra-model')
    expect(p.locator('#swap')).to_be_disabled()
    assert p.locator('#compare-list input').count() == 1
    p.locator('#text').fill('Hello')
    p.locator('#translate').click()
    expect(p.locator('#progress')).to_have_text('Готово')
    assert p.evaluate('requests.at(-1)')['engine'] == 'extra-model'
    p.locator('#source').select_option('ru')
    expect(p.locator('#target')).to_have_value('de')
    expect(p.locator('#engine')).to_have_value('')
    expect(p.locator('#translate')).to_be_disabled()
    p.locator('#engine').select_option('extra-online')
    expect(p.locator('#privacy')).to_contain_text('внешним')
    p.locator('#compare').check()
    p.locator('#target').select_option('en')
    expect(p.locator('#translate')).to_be_disabled()
    assert p.locator('#compare-list input[value=extra-online]').count() == 0
    expect(p.locator('#swap')).to_be_enabled()
    p.locator('[data-tab=dictionary]').click()
    p.locator('#dict-direction').select_option('en-de')
    expect(p.locator('#dict-sources input[value=extra-dict]')).to_be_checked()
    expect(p.locator('#dict-sources input[value=missing]')).to_be_disabled()
    expect(p.locator('#reverse')).to_be_disabled()
    p.locator('#word').fill('mare')
    p.locator('#lookup').click()
    expect(p.locator('#dict-results')).to_contain_text('Extra dictionary')
    assert p.evaluate('requests.at(-1)')['sources'] == ['extra-dict']
    assert p.evaluate('requests.at(-1)')['reverse'] == 'off'
    p.locator('#dict-sources input[value=extra-dict]').uncheck()
    expect(p.locator('#lookup')).to_be_disabled()
    p.locator('#dict-direction').select_option('en-ru')
    p.locator('#dict-direction').select_option('en-de')
    expect(p.locator('#dict-sources input[value=extra-dict]')).not_to_be_checked()
    finish(p, faults)


def empty(browser):
    for fail in (False, True):
        p, faults = start(browser, dict(languages=BASE['languages'], translators=[], dictionaries=[]), fail=fail)
        expect(p.locator('#translate')).to_be_disabled()
        expect(p.locator('#source')).to_be_disabled()
        p.locator('[data-tab=dictionary]').click()
        expect(p.locator('#lookup')).to_be_disabled()
        assert p.evaluate('requests') == []
        finish(p, faults)



def quota(browser):
    q = engine('deepl', 'DeepL', 'online', PAIRS + ['en-de', 'de-en'], requires_confirmation=True)
    catalog = {**BASE, 'languages': BASE['languages'] + [dict(id='de', native_name='Deutsch')],
               'translators': BASE['translators'] + [q, engine('extra-model', 'New model', 'offline', ['en-de', 'de-en', 'ru-de', 'de-ru'])]}
    p, faults = start(browser, catalog)
    expect(p.locator('#engine')).to_have_value('opus-mt')
    expect(p.locator('#compare-list input[value=deepl]')).not_to_be_checked()
    p.locator('#text').fill('Hello')
    p.locator('#engine').select_option('deepl')
    expect(p.locator('#privacy')).to_contain_text('квота API')
    p.once('dialog', lambda d: d.dismiss())
    p.locator('#translate').click()
    assert p.evaluate('requests') == []
    p.once('dialog', lambda d: d.accept())
    p.locator('#translate').click()
    expect(p.locator('#progress')).to_have_text('Готово')
    assert p.evaluate('requests.at(-1)')['quota_confirmed'] is True
    expect(p.locator('#results')).to_contain_text('напрямую (резервный маршрут)')
    expect(p.locator('#results')).to_contain_text('учтено символов: 5')
    # A manually selected quota engine survives compatible target changes and swaps.
    p.locator('#target').select_option('de')
    expect(p.locator('#engine')).to_have_value('deepl')
    p.locator('#swap').click()
    expect(p.locator('#engine')).to_have_value('deepl')
    assert len(p.evaluate('requests')) == 1
    p.once('dialog', lambda d: d.dismiss())
    p.locator('#translate').click()
    assert len(p.evaluate('requests')) == 1
    p.once('dialog', lambda d: d.accept())
    p.locator('#translate').click()
    expect(p.locator('#progress')).to_have_text('Готово')
    assert p.evaluate('requests.at(-1)')['quota_confirmed'] is True
    p.locator('#compare').check()
    expect(p.locator('#compare-list input[value=deepl]')).not_to_be_checked()
    expect(p.locator('#translate')).to_be_disabled()
    p.locator('#compare-list input[value=deepl]').check()
    p.once('dialog', lambda d: d.accept())
    p.locator('#translate').click()
    expect(p.locator('#progress')).to_have_text('Готово')
    assert len(p.evaluate('requests')) == 3
    p.locator('#compare-list input[value=extra-model]').check()
    p.locator('#swap').click()
    expect(p.locator('#compare-list input[value=deepl]')).to_be_checked()
    expect(p.locator('#compare-list input[value=extra-model]')).to_be_checked()
    assert len(p.evaluate('requests')) == 3
    p.once('dialog', lambda d: d.dismiss())
    p.locator('#translate').click()
    assert len(p.evaluate('requests')) == 3
    p.once('dialog', lambda d: d.accept())
    p.locator('#translate').click()
    expect(p.locator('#progress')).to_have_text('Готово')
    requests = p.evaluate('requests')
    assert len(requests) == 5
    assert {r['engine'] for r in requests[-2:]} == {'deepl', 'extra-model'}
    assert next(r for r in requests[-2:] if r['engine'] == 'deepl')['quota_confirmed'] is True
    assert 'quota_confirmed' not in next(r for r in requests[-2:] if r['engine'] == 'extra-model')
    # Incompatible engine is removed; returning does not implicitly opt in again.
    p.locator('#swap').click()
    p.locator('#target').select_option('ru')
    expect(p.locator('#compare-list input[value=deepl]')).to_have_count(0)
    expect(p.locator('#engine')).to_have_value('extra-model')
    expect(p.locator('#compare-list input[value=extra-model]')).to_be_checked()
    p.locator('#target').select_option('en')
    expect(p.locator('#compare-list input[value=deepl]')).not_to_be_checked()
    expect(p.locator('#compare-list input[value=extra-model]')).to_be_checked()
    p.locator('#compare').uncheck()
    expect(p.locator('#engine')).to_have_value('extra-model')
    assert len(p.evaluate('requests')) == 5
    finish(p, faults)
    p, faults = start(browser, {**BASE, 'translators': BASE['translators'] + [{**q, 'configured': False}]})
    assert p.locator('#engine option[value=deepl]').count() == 0
    assert p.locator('#compare-list input[value=deepl]').count() == 0
    finish(p, faults)


if __name__ == '__main__':
    with sync_playwright() as pw:
        # Prefer Playwright-managed Chromium; allow an explicit system browser for CI.
        executable = os.environ.get('OPTIMUM_CHROMIUM_PATH')
        options = {'executable_path': executable} if executable else {}
        browser = pw.chromium.launch(**options, args=['--no-sandbox'])
        try:
            baseline(browser)
            print('Baseline browser smoke passed')
            extension(browser)
            print('Registry extension browser smoke passed')
            empty(browser)
            print('Empty/error catalog browser smoke passed')
            quota(browser)
            print('Explicit quota consent browser smoke passed')
        finally:
            browser.close()
