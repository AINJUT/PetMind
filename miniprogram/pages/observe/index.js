const { apiBaseUrl } = require('../../config')
const store = require('../../store')

const MAX_BYTES = 15 * 1024 * 1024
const qualityTips = {
  face_too_small: '猫脸太小，请靠近一点再拍。',
  too_dark: '光线太暗，请移到明亮的位置重新拍摄。',
  too_bright: '猫脸过亮，请避开直射光再拍。',
  blurry: '猫脸有些模糊，请稳住手机，等画面对焦后再拍。',
  face_turned: '请从正面拍摄，让两只眼睛都能看清。',
  low_detail: '猫脸细节不清楚，请对准猫脸重新拍摄。',
  face_region_missing_detail: '部分猫脸被遮挡，请让双眼、双耳和口鼻完整露出。'
}
const isLabel = label => label === 'pain' || label === 'no_pain'
const badResult = () => new Error('暂时无法读取观察结果，请重试。')

function describe(prediction) {
  if (!prediction || !Array.isArray(prediction.faces)) throw badResult()
  const { status, faces } = prediction
  const face = faces[0]
  let risk = 'unknown'
  let title = '这张照片暂时无法判断'
  let detail = ''
  let items = []
  if (status === 'classified' && faces.length === 1 && face && isLabel(face.label)) {
    risk = face.label === 'pain' ? 'high' : 'low'
    title = risk === 'high' ? '照片提示可能存在疼痛迹象' : '照片中未见明显疼痛迹象'
    detail = risk === 'high'
      ? '请留意猫咪的精神、食欲和活动。若异常持续或加重，请联系兽医。'
      : '单张照片仅反映当时的面部表现。如果猫咪的日常状态出现异常，请咨询兽医。'
  } else if (status === 'poor_quality' && faces.length === 1 && face && typeof face.issue === 'string') {
    detail = qualityTips[face.issue] || '请使用清晰、光线均匀的正面猫脸照片重新拍摄。'
  } else if (status === 'no_face_detected' && !faces.length) {
    detail = '未检测到猫脸，请选择五官清晰的正面猫咪照片。'
  } else if (status === 'multiple_faces' && faces.length > 1) {
    const size = prediction.image_size
    if (!Array.isArray(size) || size.length !== 2 || !size.every(n => Number.isFinite(n) && n > 0)) throw badResult()
    const [w, h] = size
    title = '照片里有多只猫咪'
    detail = '请换一张单猫照片，以便将结果保存到对应的猫咪档案。'
    items = faces.map((item, i) => {
      if (!item || (!isLabel(item.label) && !item.issue) || !Array.isArray(item.box)
        || item.box.length !== 4 || !item.box.every(Number.isFinite)) throw badResult()
      const [x, y, right, bottom] = item.box
      if (right <= x || bottom <= y) throw badResult()
      return {
        number: i + 1,
        summary: item.issue ? '无法判断' : item.label === 'pain' ? '提示可能疼痛' : '未见明显迹象',
        style: 'left:' + (100*x/w) + '%;top:' + (100*y/h) + '%;width:' + (100*(right-x)/w) + '%;height:' + (100*(bottom-y)/h) + '%;'
      }
    })
  } else {
    throw badResult()
  }
  return { status, risk, title, summary: title, detail, faces: items }
}

Page({
  data: {
    phase: 'idle', error: '', choosing: false, catName: '', result: null, preview: '',
    feedback: '', feedbackOptions: ['基本符合', '不符合', '不确定'],
    visitIndex: 0, visitOptions: ['暂不填写', '没有', '是']
  },

  onLoad() {
    this.sequence = 0
    this.refreshProfile()
  },

  refreshProfile() {
    const profile = store.getProfile()
    this.setData({ catName: profile ? profile.name : '' })
    return profile
  },

  onShow() {
    const profile = this.refreshProfile()
    if (this.owner && (!profile || profile.id !== this.owner)) this.retry()
  },

  onHide() {
    if (this.data.phase === 'analyzing') this.retry()
  },

  onUnload() {
    this.invalidate()
  },

  invalidate() {
    this.sequence++
    if (this.task) this.task.abort()
    this.task = null
  },

  retry() {
    this.invalidate()
    this.owner = null
    this.saved = false
    this.setData({ phase: 'idle', result: null, error: '', preview: '', choosing: false, feedback: '', visitIndex: 0 })
  },

  cancelAnalysis() {
    this.retry()
  },

  choosePhoto(event) {
    if (this.data.choosing || this.data.phase === 'analyzing') return
    const profile = this.refreshProfile()
    if (!profile) {
      wx.switchTab({ url: '/pages/profile/index' })
      return
    }
    this.retry()
    this.owner = profile.id
    const token = this.sequence
    this.setData({ choosing: true })
    wx.chooseMedia({
      count: 1, mediaType: ['image'], sourceType: [event.currentTarget.dataset.source],
      success: response => {
        if (token !== this.sequence) return
        const file = response.tempFiles && response.tempFiles[0]
        if (!file || !file.tempFilePath) return this.fail(token, '无法读取照片，请重新选择。')
        if (file.size > MAX_BYTES) return this.fail(token, '请选择 15 MB 以内的照片。')
        this.setData({ choosing: false, phase: 'analyzing' })
        wx.getFileSystemManager().readFile({
          filePath: file.tempFilePath,
          success: read => {
            if (token !== this.sequence) return
            if (!read.data || !read.data.byteLength) return this.fail(token, '照片内容为空，请重新选择。')
            if (read.data.byteLength > MAX_BYTES) return this.fail(token, '请选择 15 MB 以内的照片。')
            this.analyze(read.data, file.tempFilePath, token)
          },
          fail: () => this.fail(token, '无法读取照片，请重新选择。')
        })
      },
      fail: error => {
        if (token !== this.sequence) return
        this.fail(token, /cancel/i.test(error.errMsg || '') ? '' : '未能打开相机或相册，请检查微信权限后重试。')
      }
    })
  },

  fail(token, message) {
    if (token !== this.sequence) return
    this.task = null
    this.setData({ phase: 'idle', error: message, choosing: false })
  },

  analyze(bytes, path, token) {
    if (!apiBaseUrl) return this.fail(token, '观察服务暂未连接，请稍后重试。')
    this.task = wx.request({
      url: apiBaseUrl.replace(/\/$/, '') + '/predict', method: 'POST', data: bytes,
      header: { 'content-type': 'application/octet-stream' }, timeout: 45000,
      success: response => {
        if (token !== this.sequence) return
        this.task = null
        if (response.statusCode !== 200) {
          const message = response.statusCode === 400 ? '图片格式或尺寸不支持，请选择 2400 万像素以内的有效照片。'
            : response.statusCode === 413 ? '请选择 15 MB 以内的照片。' : '观察服务暂不可用，请稍后重试。'
          return this.fail(token, message)
        }
        try {
          const result = describe(response.data)
          const preview = result.status === 'multiple_faces'
            ? (response.data.preview_jpeg ? 'data:image/jpeg;base64,' + response.data.preview_jpeg : path) : ''
          this.setData({ phase: 'result', result, preview })
        } catch (error) {
          this.fail(token, error.message)
        }
      },
      fail: error => this.fail(token, /timeout/i.test(error.errMsg || '') ? '分析超时，请重新选择照片。' : '无法连接观察服务，请检查网络后重试。')
    })
  },

  hidePreview() {
    this.setData({ preview: '' })
  },

  setFeedback(event) {
    const feedback = event.currentTarget.dataset.value
    if (this.data.feedbackOptions.includes(feedback)) this.setData({ feedback })
  },

  setVisit(event) {
    const index = Number(event.detail.value)
    if (this.data.visitOptions[index]) this.setData({ visitIndex: index })
  },

  saveResult() {
    const result = this.data.result
    if (this.saved || !result || result.status === 'multiple_faces') return
    const profile = store.getProfile()
    if (!profile || profile.id !== this.owner) return this.retry()
    try {
      store.saveRecord({
        risk: result.risk, summary: result.summary, status: result.status, detail: result.detail,
        feedback: this.data.feedback, visit: this.data.visitOptions[this.data.visitIndex]
      })
    } catch {
      this.setData({ error: '保存失败，请检查设备存储空间后重试。' })
      return
    }
    this.saved = true
    this.retry()
    wx.switchTab({ url: '/pages/history/index' })
  }
})
