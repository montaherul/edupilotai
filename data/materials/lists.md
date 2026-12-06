# Lists

A list is an ordered collection of values written inside square brackets. It can hold numbers, strings, or a mixture of both. Lists are useful whenever you need to keep several related items together.

```python
fruits = ["apple", "banana", "cherry"]
numbers = [10, 20, 30]
print(fruits)    # ['apple', 'banana', 'cherry']
print(numbers)   # [10, 20, 30]
```

An empty list is written as `[]`. Use `list()` to build one from another sequence.

## Indexing

Each item has a position called an index, and Python counts from zero. `items[0]` is the first item. Negative indices count backwards from the end, so `items[-1]` is the last item and `items[-2]` is the one before it.

```python
fruits = ["apple", "banana", "cherry"]
print(fruits[0])     # apple
print(fruits[-1])    # cherry
print(len(fruits))   # 3
```

`len()` returns the number of items. Asking for an index outside the list, such as `fruits[3]` when the length is three, raises an `IndexError`.

## Changing a list

Lists are **mutable**: their contents can be changed after creation. `append()` adds one item at the end, `insert()` puts an item at a chosen position, and `remove()` deletes the first matching value. You can also replace an item by assigning to its index.

```python
fruits = ["apple", "banana"]
fruits.append("cherry")
fruits.insert(1, "orange")
print(fruits)   # ['apple', 'orange', 'banana', 'cherry']
fruits.remove("orange")
print(fruits)   # ['apple', 'banana', 'cherry']
```

```python
nums = [5, 2, 9]
nums[1] = 7
print(nums)     # [5, 7, 9]
```

## Slicing

A slice `items[start:stop]` returns a new list from `start` up to but not including `stop`. Leaving out either bound means "from the beginning" or "to the end". A step selects every nth item.

```python
nums = [0, 1, 2, 3, 4, 5]
print(nums[1:4])    # [1, 2, 3]
print(nums[:2])     # [0, 1]
print(nums[-2:])    # [4, 5]
print(nums[::2])    # [0, 2, 4]
```

## Iterating over lists

A `for` loop visits each item in order. Use `len()` with `range()` only when you really need the index; otherwise loop over the items directly.

```python
for fruit in ["apple", "banana"]:
    print(fruit)
# apple
# banana
```

## Mutability and references

Assigning one list to another name does not copy it: both names point to the same list. Changes through either name are therefore visible through both. Use `list(existing)` or `existing[:]` to make a separate copy.

```python
a = [1, 2]
b = a
b.append(3)
print(a)   # [1, 2, 3]
```
