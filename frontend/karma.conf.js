// O console.log atrasado travava o fim da suíte (E365): o Karma não captura o console.
// Com `karmaConfig`, o Angular não põe a configuração dele: o resto aqui repete a padrão.
module.exports = (config) => config.set({
  frameworks: ['jasmine'],
  plugins: [
    require('karma-jasmine'),
    require('karma-chrome-launcher'),
    require('karma-jasmine-html-reporter'),
    require('karma-coverage'),
  ],
  client: { captureConsole: false },
  jasmineHtmlReporter: { suppressAll: true },
  coverageReporter: {
    dir: require('path').join(__dirname, 'coverage'),
    subdir: '.',
    reporters: [{ type: 'html' }, { type: 'text-summary' }],
  },
  reporters: ['progress', 'kjhtml'],
  browsers: ['Chrome'],
});
