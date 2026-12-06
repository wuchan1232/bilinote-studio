import axios, { AxiosHeaders, AxiosInstance, AxiosResponse } from 'axios';
import toast from 'react-hot-toast'
import { getStudioToken, STUDIO_TOKEN_HEADER } from './studioAuth'

// 统一响应类型
export interface IResponse<T = any> {
  code: number;
  msg: string;
  data: T;
}

// 允许调用方在 axios 配置里带 suppressToast: true，让拦截器对【预期内的失败】
// 不弹全局红 toast（例如 onboarding 撞名重试、轮询健康检查）。业务代码自己 catch 处理。
declare module 'axios' {
  export interface AxiosRequestConfig {
    suppressToast?: boolean
  }
}

// 模拟一个消息提示函数 (实际项目中会使用UI库的组件，如 Ant Design 的 message 或 Element UI 的 ElMessage)
// This function simulates a message display (in real projects, you'd use a UI library's component)

const baseURL = import.meta.env.VITE_API_BASE_URL;

// 创建实例
 const request: AxiosInstance = axios.create({
  baseURL: baseURL || '/api',
  timeout: 10000,
});

// 桌面受控模式下自动附加会话令牌
request.interceptors.request.use(async config => {
  const token = await getStudioToken()
  if (token) {
    const headers = AxiosHeaders.from(config.headers)
    headers.set(STUDIO_TOKEN_HEADER, token)
    config.headers = headers
  }
  return config
})

// 响应拦截器
request.interceptors.response.use(
  async (response: AxiosResponse<IResponse>) => {
    if (response.config.responseType === 'blob' && response.data instanceof Blob) {
      if (!response.data.type.includes('json')) return response;
      try { response.data = JSON.parse(await response.data.text()) }
      catch { return Promise.reject({ code: -1, msg: '下载响应无效，请稍后重试', data: null }) }
    }
    const res = response.data;
    if (res.code === 0) {
      // 业务成功，可以根据需要显示成功消息，或者不显示（如果操作本身就是可见的）
      // showMessage('success', res.msg || '操作成功'); // 如果需要显示成功消息
      return res.data; // 返回data部分，简化后续业务代码
    } else {
      // 业务错误，统一显示后端返回的错误消息（除非调用方显式 suppressToast）
      if (!response.config?.suppressToast) {
        toast.error(res.msg || '操作失败，请稍后再试');
      }
      return Promise.reject(res); // 拒绝Promise，让业务代码可以捕获并处理
    }
  },
  async (error) => {
    if (error?.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()) }
      catch { error.response.data = { code: error.response.status, msg: '诊断包下载失败，请稍后重试', data: null } }
    }
    const suppress = error?.config?.suppressToast === true
    // 网络/服务器错误
    const res = error?.response?.data as IResponse | undefined;
    if (res) {
      // 如果后端有返回错误信息，则显示后端信息
      if (!suppress) toast.error(res.msg || '服务器错误，请稍后再试');
      return Promise.reject(res);
    } else {
      const chatTimeout = /^\/chat\/(ask|compact)$/.test(error?.config?.url || '') &&
        ['ECONNABORTED', 'ETIMEDOUT'].includes(error?.code)
      const message = chatTimeout
        ? '等待回复已超过 120 秒，本次等待已结束。后端或模型服务可能仍在处理，请稍后再试，避免连续重复发送。'
        : '请求失败，请检查网络连接'
      // 没有响应数据（如网络中断），显示通用网络错误
      if (!suppress) toast.error(message)
      return Promise.reject({
        code: -1,
        msg: message,
        data: chatTimeout ? { error_details: {
          http_status: null, upstream_code: null, request_id: null,
          occurred_at: new Date().toISOString(), kind: 'client_timeout',
          detail: '浏览器等待超时，未收到后端最终结果；上游可能仍在处理。请按发生时间核对服务商调用记录。',
          protocol: (() => { try { const payload = typeof error.config.data === 'string' ? JSON.parse(error.config.data) : error.config.data; return payload?.protocol || 'openai-chat' } catch { return 'openai-chat' } })(),
        } } : null
      } as IResponse);
    }
  }
);

export default request
