class Lazy {
  #create
  #value

  constructor(create) {
    this.#create = create
  }

  get value() {
    if (this.#create) {
      this.#value = this.#create()
      this.#create = undefined
    }
    return this.#value
  }
}

module.exports = { Lazy }