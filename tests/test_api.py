import base64, http.cookiejar, json, os, pathlib, sys, tempfile, threading, unittest, urllib.request, urllib.error
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import server
server.PG_URL=None
server.CLOUD=False
class Client:
    def __init__(self,base):
        self.base=base;self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(self,path,method='GET',data=None,status=200,raw=False):
        req=urllib.request.Request(self.base+'/api/'+path,method=method,data=(json.dumps(data or {}).encode() if method!='GET' else None),headers={'Content-Type':'application/json'})
        try: res=self.opener.open(req,timeout=10)
        except urllib.error.HTTPError as e: res=e
        assert res.status==status,(res.status,res.read(),method,path)
        return res.read() if raw else json.load(res)
class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();server.DB=pathlib.Path(cls.tmp.name)/'test.sqlite';server.init()
        cls.http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler);threading.Thread(target=cls.http.serve_forever,daemon=True).start();cls.base='http://127.0.0.1:'+str(cls.http.server_port)
    @classmethod
    def tearDownClass(cls): cls.http.shutdown();cls.http.server_close();cls.tmp.cleanup()
    def test_full_workflow(self):
        owner,member,outsider=map(Client,[self.base]*3)
        for c,name,email in [(owner,'Test Owner','owner@example.test'),(member,'Dev Member','dev@example.test'),(outsider,'Outsider','out@example.test')]:
            c.request('register','POST',{'name':name,'email':email,'password':'testpassword!','skills':'frontend design' if c==member else 'backend'})
        oid=owner.request('me')['id'];mid=member.request('me')['id'];xid=outsider.request('me')['id']
        p='projects/'+owner.request('projects','POST',{'name':'Integration test','description':'Example project','deadline':'2030-01-01'})['id']
        outsider.request(p,status=404);member.request(p,status=404)
        owner.request(p+'/members','POST',{'email':'dev@example.test'});self.assertEqual(member.request(p)['role'],'Member')
        member.request(p+'/members','POST',{'email':'out@example.test'},status=403)
        t=owner.request(p+'/tasks','POST',{'title':'Build dashboard','assignee':mid,'deadline':'2030-01-01','priority':'High','description':'Implement charts'})['id']
        outsider.request(p+'/tasks/'+t,'PATCH',{'status':'Completed'},status=404)
        member.request(p+'/tasks/'+t,'PATCH',{'status':'In Progress'})
        member.request(p+'/tasks/'+t+'/comments','POST',{'body':'Started working'})
        self.assertEqual(owner.request(p+'/tasks/'+t+'/comments')[0]['body'],'Started working')
        member.request(p+'/tasks/'+t,'PATCH',{'status':'Completed'})
        self.assertEqual(owner.request(p)['insights']['completed'],1)
        owner.request(p+'/messages','POST',{'body':'Team notice'})
        member.request(p+'/messages','POST',{'body':'Private DM','recipient':oid})
        member.request(p+'/messages','POST',{'body':'Not permitted','recipient':xid},status=400)
        self.assertEqual(len(owner.request(p+'/messages')),2)
        outsider.request(p+'/messages',status=404)
        # A third project member may see the shared channel, but not other users' DMs.
        owner.request(p+'/members','POST',{'email':'out@example.test'})
        self.assertEqual([m['body'] for m in outsider.request(p+'/messages')],['Team notice'])
        content=b'example file';f=owner.request(p+'/files','POST',{'name':'notes.txt','content':base64.b64encode(content).decode()})[0]
        self.assertEqual(member.request(p+'/files/'+f['id'],raw=True),content)
        owner.request(p+'/members/'+xid,'DELETE');outsider.request(p+'/files/'+f['id'],status=404)
        recommendation=owner.request(p+'/assistant','POST',{'action':'distribute','text':'frontend design'})['recommendations']
        self.assertEqual(recommendation[0]['id'],mid)
        drafts=owner.request(p+'/assistant','POST',{'action':'meeting','text':'Action: create dashboard; Review tests'})['drafts'];self.assertEqual(len(drafts),2)
        self.assertIn('Weekly project report',owner.request(p+'/assistant','POST',{'action':'report'})['text'])
        self.assertNotIn('Private DM',owner.request(p+'/assistant','POST',{'action':'summary'})['text'])
        owner.request('logout','POST');owner.request('me',status=401)
        owner.request('login','POST',{'email':'owner@example.test','password':'testpassword!'});self.assertEqual(owner.request('me')['id'],oid)
        member.request(p,'DELETE',status=403)
        owner.request(p,'DELETE');owner.request(p,status=404);member.request(p,status=404)
if __name__=='__main__':unittest.main()
