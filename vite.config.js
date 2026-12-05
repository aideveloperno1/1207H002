import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  root:'web', plugins:[react()],
  server:{host:'127.0.0.1',port:5175,strictPort:true,proxy:{'/api':'http://127.0.0.1:8003'}},
  build:{outDir:'../dist',emptyOutDir:true}
});
