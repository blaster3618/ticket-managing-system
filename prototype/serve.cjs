// Local, throwaway preview only. This server intentionally refuses production mode.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
if (process.env.NODE_ENV === 'production') throw new Error('This prototype is not a production application.');
const files = {'/prototype/':'index.html','/prototype/style.css':'style.css','/prototype/app.js':'app.js'};
const mime = {'.html':'text/html; charset=utf-8','.css':'text/css; charset=utf-8','.js':'text/javascript; charset=utf-8'};
http.createServer((req,res)=>{
  const pathname = new URL(req.url,'http://localhost').pathname;
  if(pathname==='/'||pathname==='/prototype'){res.writeHead(302,{Location:'/prototype/'});return res.end();}
  const file=files[pathname];
  if(!file){res.writeHead(404);return res.end('Not found');}
  res.writeHead(200,{'Content-Type':mime[path.extname(file)],'Cache-Control':'no-store'});
  res.end(fs.readFileSync(path.join(__dirname,file)));
}).listen(8765,'127.0.0.1',()=>console.log('Prototype: http://127.0.0.1:8765/prototype/?variant=A'));
