//
// file       : vite.config.ts
// Author     : zhizi
// Date       : 2026-09-15 01:15:00
// LastEditors: zhizi
// LastEditTime: 2026-11-09 15:12:01
// Description: Vue 3 前端 Vite 开发与构建配置
//
// Copyright (c) 2026 by ZHIZI, All Rights Reserved.
//

import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  /** 支持隔离验收服务端口，同时保留本地默认代理。 */
  const env = loadEnv(mode, '.', 'QZONE_MEMORY_')
  return {
    plugins: [vue()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': env.QZONE_MEMORY_API_PROXY_TARGET || 'http://127.0.0.1:8000',
      },
    },
  }
})
