const key = 'petmind.wechat.v1'
function read() {
  return wx.getStorageSync(key) || { profile: { id: 'guest', name: '我的猫咪' }, records: [] }
}
function write(state) { wx.setStorageSync(key, state) }
function getProfile() { return read().profile }
function saveProfile(fields) {
  const state = read()
  state.profile = Object.assign({}, fields, { id: state.profile.id })
  write(state)
}
function listRecords() { return read().records }
function saveRecord(record) {
  const state = read()
  const saved = Object.assign({}, record, {
    id: record.id || Date.now().toString(36) + Math.random().toString(36).slice(2, 8),
    createdAt: record.createdAt || new Date().toISOString(), catId: state.profile.id
  })
  state.records = [saved].concat(state.records.filter(item => item.id !== saved.id))
  write(state)
  return saved
}
function updateFeedback(id, feedback) {
  const state = read()
  const record = state.records.find(item => item.id === id)
  if (!record) throw new Error('记录已删除')
  record.feedback = feedback
  write(state)
}
function removeRecord(id) {
  const state = read()
  state.records = state.records.filter(item => item.id !== id)
  write(state)
}
function clear() {
  write({ profile: { id: 'guest-' + Date.now().toString(36) + Math.random().toString(36).slice(2), name: '我的猫咪' }, records: [] })
}
module.exports = { getProfile, saveProfile, listRecords, saveRecord, updateFeedback, removeRecord, clear }
