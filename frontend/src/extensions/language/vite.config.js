import originalConfig from '../../../vite.config.js';

const languageExtension = {
  name: 'trick-or-bot-language-extension',

  transformIndexHtml() {
    return [
      {
        tag: 'script',
        attrs: {
          type: 'module',
          src: '/src/extensions/language/domTranslator.js',
        },
        injectTo: 'head',
      },
      {
        tag: 'script',
        attrs: {
          type: 'module',
          src: '/src/extensions/language/ReactLanguagePicker.jsx',
        },
        injectTo: 'head',
      },
    ];
  },
};

export default {
  ...originalConfig,
  plugins: [
    ...(originalConfig.plugins ?? []),
    languageExtension,
  ],
};
