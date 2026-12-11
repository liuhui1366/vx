import { ensureAuthenticated } from './services/api';

App({
  globalData: {
    userId: '',
  },

  onLaunch() {
    ensureAuthenticated()
      .then((session) => {
        this.globalData.userId = session.userId;
      })
      .catch(() => {
        // 首页仍会按需重试登录并提示用户
      });
  },
});
