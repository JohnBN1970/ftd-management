from pathlib import Path
from server import app

ROOT = Path(__file__).resolve().parent

def test_external_stylesheet_is_served():
    with app.test_client() as client:
        response = client.get('/static/ftd.css')
        assert response.status_code == 200
        assert response.mimetype == 'text/css'
        assert b'.customer-fields' in response.data
        assert b'@media(max-width:640px)' in response.data

def test_responsive_template_contract():
    html = (ROOT / 'templates' / 'index.html').read_text(encoding='utf-8')
    assert 'href="/static/ftd.css"' in html
    assert '<style' not in html
    assert '.style.cssText' not in html
    assert 'aria-controls="nav"' in html
    assert 'aria-expanded="false"' in html
    assert 'customerWorks=await api' in html
    assert 'customer-fields' in html
