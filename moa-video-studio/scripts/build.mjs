import {readFile,writeFile,mkdir,rm,cp} from 'node:fs/promises';
const files={viewer:'viewer.html',admin:'admin.html',viewerJS:'viewer.js',adminJS:'admin.js',css:'style.css'};
const pages=Object.fromEntries(await Promise.all(Object.entries(files).map(async([k,f])=>[k,await readFile('src/pages/'+f,'utf8')])));
await writeFile('src/ui.generated.js','export const pages = '+JSON.stringify(pages)+';\n');
await rm('dist',{recursive:true,force:true});
await mkdir('dist/server',{recursive:true});await mkdir('dist/client/media',{recursive:true});await mkdir('dist/.openai',{recursive:true});
const worker=await readFile('src/worker.js','utf8');
// A string replacement would interpret $ sequences in embedded scripts (e.g. $$).
const bundled = worker.replace("import { pages } from './ui.generated.js';", () => 'const pages = '+JSON.stringify(pages)+';');
await writeFile('dist/server/index.js', bundled);
await cp('src/media','dist/client/media',{recursive:true});
await cp('drizzle','dist/server/drizzle',{recursive:true});
await cp('.openai/hosting.json','dist/.openai/hosting.json');
await writeFile('dist/server/wrangler.json',JSON.stringify({name:'moa-video-studio',main:'index.js',compatibility_date:'2026-01-01',assets:{directory:'../client',binding:'ASSETS',run_worker_first:true},d1_databases:[{binding:'DB',database_name:'moa-studio',database_id:'00000000-0000-4000-8000-000000000000',migrations_dir:'drizzle'}]},null,2));
console.log('Built Worker, protected UI, media assets and database migration.');
