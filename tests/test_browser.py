"""Optional full-browser smoke test (requires Playwright and Chromium)."""
import pathlib,sys,tempfile,threading,os
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import server
server.PG_URL=None
server.CLOUD=False
from playwright.sync_api import sync_playwright
def run():
    with tempfile.TemporaryDirectory() as tmp:
        server.DB=pathlib.Path(tmp)/'browser.sqlite';server.init();http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler);threading.Thread(target=http.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{http.server_port}'
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get('CHROME_PATH','/usr/bin/chromium'),headless=True,timeout=15000,args=['--no-sandbox','--no-zygote','--single-process','--disable-gpu','--disable-dev-shm-usage'])
            pg=browser.new_page(viewport={'width':1440,'height':900});errors=[];pg.on('pageerror',lambda err:errors.append(str(err)))
            pg.goto(base);pg.get_by_role('button',name='Create an account').click()
            pg.get_by_label('Your name').fill('Ronit Demo');pg.get_by_label('Email address').fill('demo@example.test');pg.get_by_label('Password').fill('safe-demo-password');pg.get_by_label('Skills').fill('frontend, design')
            pg.get_by_role('button',name='Create account',exact=True).click();pg.get_by_role('button',name='Create first project').click()
            pg.get_by_label('Project name').fill('Team Sync Demo');pg.get_by_label('Description').fill('Build an intelligent collaboration workspace.');pg.get_by_label('Deadline').fill('2030-01-01');pg.get_by_role('button',name='Create project',exact=True).click()
            pg.get_by_role('heading',name='Team Sync Demo').wait_for()
            pg.get_by_role('button',name='+ Create task').click();pg.get_by_label('Task title').fill('Design dashboard');pg.get_by_label('Description').fill('Create responsive board');pg.get_by_label('Assign to').select_option(label='Ronit Demo');pg.get_by_label('Priority').select_option('High');pg.get_by_role('button',name='Create task',exact=True).click()
            pg.get_by_text('Design dashboard',exact=True).wait_for()
            pg.get_by_role('button',name='Tasks',exact=True).click();pg.get_by_role('heading',name='Task board').wait_for()
            pg.get_by_placeholder('Search tasks…').fill('not present');assert pg.get_by_text('Design dashboard',exact=True).count()==0;pg.get_by_placeholder('Search tasks…').fill('Design dashboard');pg.get_by_text('Design dashboard',exact=True).wait_for();pg.get_by_label('Change task status').select_option('Completed');pg.locator('.lane').filter(has_text='Completed').get_by_text('Design dashboard').wait_for()
            pg.get_by_role('button',name='Team chat',exact=True).click();pg.get_by_label('Message',exact=True).fill('Hello team');pg.get_by_role('button',name='Send',exact=True).click();pg.get_by_text('Hello team',exact=True).wait_for();pg.get_by_label('Message',exact=True).fill('https://example.com');pg.get_by_role('button',name='Send',exact=True).click();pg.get_by_role('link',name='https://example.com').wait_for()
            pg.get_by_role('button',name='Intelligence',exact=True).click();pg.get_by_role('button',name='Meeting → tasks').click();pg.get_by_label('Meeting notes').fill('Action: build API; Review tests');pg.get_by_role('button',name='Generate',exact=True).click();pg.get_by_text('Action: build API',exact=True).first.wait_for();pg.get_by_role('button',name='Review & create').first.click();pg.get_by_role('button',name='Create task',exact=True).click();pg.get_by_text('Task added',exact=True).wait_for();pg.get_by_role('button',name='Weekly report').click();pg.get_by_role('button',name='Generate',exact=True).click();pg.get_by_text('Weekly project report',exact=False).wait_for();pg.get_by_role('button',name='Close',exact=True).click()
            pg.get_by_role('button',name='Files',exact=True).click();pg.get_by_role('button',name='+ Upload file').click();pg.locator('input[type=file]').set_input_files({'name':'example.txt','mimeType':'text/plain','buffer':b'example'});pg.get_by_role('button',name='Upload',exact=True).click();pg.get_by_text('example.txt').wait_for()
            pg.get_by_role('button',name='Overview',exact=True).click();pg.get_by_role('heading',name='Team Sync Demo').wait_for()
            pg.screenshot(path='/tmp/teamsync-desktop.png',full_page=True)
            pg.set_viewport_size({'width':390,'height':844});pg.screenshot(path='/tmp/teamsync-mobile.png',full_page=True)
            assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
            assert not errors,errors
            browser.close();print('BROWSER PASS: registration, project, tasks, status, chat, meeting drafts, file upload, responsive layout; no JavaScript errors')
        http.shutdown();http.server_close()
if __name__=='__main__':run()
