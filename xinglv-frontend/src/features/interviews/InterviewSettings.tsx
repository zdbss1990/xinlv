import { useState } from 'react'
import { Button, Checkbox, Radio, Steps } from 'antd'
import { Choice } from '../../components/Select'
import type { Resume } from '../resumes/Resumes'

export type InterviewPreferences = {
  language: '中文' | 'English'
  mode: '文字' | '语音'
  voice: '女声' | '男声'
}
export const defaultPreferences: InterviewPreferences = { language: '中文', mode: '文字', voice: '女声' }

export function InterviewSettings({ step, title, setTitle, track, setTrack, tracks, resumes, resumeId, setResumeId, round, setRound, preferences, setPreferences, next, back, start }: {
  step: number; title: string; setTitle: (value: string) => void; track: string; setTrack: (value: string) => void; tracks: string[]
  resumes: Resume[]; resumeId: string; setResumeId: (value: string) => void; round: string; setRound: (value: string) => void
  preferences: InterviewPreferences; setPreferences: (value: InterviewPreferences) => void
  next: () => void; back: () => void; start: () => void
}) {
  const [microphone, setMicrophone] = useState(true)
  const [speaker, setSpeaker] = useState(true)
  const [testing, setTesting] = useState(false)
  const [status, setStatus] = useState('')
  const resume = resumes.find(item => item.id === resumeId)
  const testMicrophone = async () => {
    setTesting(true)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      stream.getTracks().forEach(item => item.stop())
      setStatus('麦克风已连接，浏览器已取得访问权限。')
    } catch {
      setStatus('未能访问麦克风。请检查设备和浏览器权限。')
    } finally { setTesting(false) }
  }
  const testSpeaker = async () => {
    try {
      const context = new AudioContext()
      await context.resume()
      const oscillator = context.createOscillator()
      const gain = context.createGain()
      gain.gain.value = 0.12
      oscillator.connect(gain).connect(context.destination)
      oscillator.onended = () => { void context.close() }
      oscillator.start()
      oscillator.stop(context.currentTime + 0.35)
      setStatus('测试音已播放，请确认能否听到。')
    } catch { setStatus('无法播放测试音，请检查扬声器。') }
  }
  return <section className="interview-wizard">
    <h1>新建面试</h1>
    <Steps current={step} size="small" items={[{ title: '基本信息' }, { title: '面试设置' }]} />
    {step === 1 && <p className="wizard-context">{title} / {resume?.title ?? '未选择简历'}</p>}
    <form onSubmit={event => {
      event.preventDefault()
      if (!title.trim()) return
      if (step === 0) next()
      else if (preferences.mode === '语音' || preferences.language === 'English') setStatus('当前题库场次支持中文文字作答，请调整设置后开始。')
      else start()
    }}>
      <div className="wizard-panel">
        {step === 0 ? <>
          <div className="wizard-row"><label htmlFor="interview-title">职位或练习名称</label><input id="interview-title" required value={title} onChange={event => setTitle(event.target.value)} /></div>
          <div className="wizard-row"><strong>题库方向</strong><Choice label="题库方向" value={track} options={tracks} onChange={setTrack} /></div>
          <div className="wizard-row"><strong>参考简历</strong><Choice label="参考简历" value={resumeId} options={[{ value: '', label: '暂不选择' }, ...resumes.map(item => ({ value: item.id, label: item.title }))]} onChange={setResumeId} /></div>
        </> : <>
          <div className="wizard-row"><strong>面试类型</strong><Radio.Group aria-label="面试类型" optionType="button" buttonStyle="solid" value={round} options={['综合面', '专业能力面', 'HR 面']} onChange={event => setRound(event.target.value)} /></div>
          <div className="wizard-row"><strong>面试语言</strong><Radio.Group aria-label="面试语言" value={preferences.language} options={['中文', 'English']} onChange={event => { setStatus(''); setPreferences({ ...preferences, language: event.target.value }) }} /></div>
          <div className="wizard-row"><strong>作答方式</strong><Radio.Group aria-label="作答方式" value={preferences.mode} options={['文字', '语音']} onChange={event => { setStatus(''); setPreferences({ ...preferences, mode: event.target.value }) }} /></div>
          <div className="wizard-row"><strong>面试官</strong><Radio.Group aria-label="面试官声音" value={preferences.voice} options={['女声', '男声']} onChange={event => setPreferences({ ...preferences, voice: event.target.value })} /></div>
          <div className="wizard-device">
            <Checkbox checked={microphone} onChange={event => setMicrophone(event.target.checked)}>麦克风</Checkbox>
            <Checkbox checked={speaker} onChange={event => setSpeaker(event.target.checked)}>扬声器</Checkbox>
            <Button disabled={!microphone} loading={testing} onClick={() => void testMicrophone()}>开始测试</Button>
            <Button disabled={!speaker} onClick={() => void testSpeaker()}>播放测试音</Button>
          </div>
          {status && <p role="status" className="wizard-feedback">{status}</p>}
        </>}
      </div>
      <footer>{step === 1 && <Button onClick={back}>上一步</Button>}<Button type="primary" htmlType="submit" disabled={!title.trim()}>{step === 0 ? '下一步' : '开始面试'}</Button></footer>
    </form>
  </section>
}
