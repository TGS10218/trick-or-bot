import baseConfig from '../../frontend/src/extensions/language/vite.config.js';
import { readFile } from 'node:fs/promises';

const customFiles = new URL('./', import.meta.url);

const extraPlugin = {
  name: 'trick-or-bot-extra-translation',

  configureServer(server) {
    server.middlewares.use(async (req, res, next) => {
      const files = {
        '/__tob_extra/extraTranslations.js': 'extraTranslations.js',
        '/__tob_extra/extraDomTranslator.js': 'extraDomTranslator.js',
      };

      const filename = files[req.url?.split('?')[0]];

      if (!filename) return next();

      try {
        const content = await readFile(
          new URL(filename, customFiles),
          'utf8'
        );

        res.setHeader('Content-Type', 'text/javascript; charset=utf-8');
        res.end(content);
      } catch (error) {
        next(error);
      }
    });
  },

  transformIndexHtml() {
    return [{
      tag: 'script',
      attrs: {
        type: 'module',
        src: '/__tob_extra/extraDomTranslator.js',
      },
      injectTo: 'head',
    }];
  },
};

export default {
  ...baseConfig,
  plugins: [
    ...(baseConfig.plugins ?? []),
    extraPlugin,
  ],
};
