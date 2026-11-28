const store = require('../../store')
const labels = { high:'提示可能疼痛', low:'未见明显迹象', unknown:'无法判断' }
Page({
  data: { ranges:[7,30,90], range:7, rangeIndex:0, filters:['全部','提示可能疼痛','未见明显迹象','无法判断'], filter:0 },
  onShow() { this.refresh() },
  refresh() {
    const rows = store.listRecords().map(record => {
      const date = new Date(record.createdAt)
      return Object.assign({}, record, { label:labels[record.risk] || labels.unknown, time:date.toLocaleDateString() + ' ' + date.toTimeString().slice(0,5) })
    })
    const recent = rows.filter(row => Date.parse(row.createdAt) >= Date.now() - this.data.range * 86400000)
    this.setData({
      counts: Object.values(labels).map(label => ({ label, count:recent.filter(row => row.label === label).length })),
      rows: rows.filter(row => !this.data.filter || row.label === this.data.filters[this.data.filter])
    })
  },
  setRange(e) { this.setData({rangeIndex:Number(e.detail.value), range:this.data.ranges[Number(e.detail.value)]}); this.refresh() },
  setFilter(e) { this.setData({filter:Number(e.detail.value)}); this.refresh() },
  remove(e) {
    const id = e.currentTarget.dataset.id
    wx.showModal({ title:'删除这条观察记录？', success: result => {
      if (result.confirm) { try { store.removeRecord(id); this.refresh() } catch { wx.showToast({title:'删除失败',icon:'none'}) } }
    } })
  }
})
